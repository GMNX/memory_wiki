from __future__ import annotations

from uuid import UUID

from celery import Task

from app.core.config import get_settings
from app.core.container import build_container
from app.core.errors import AppError
from app.services.memory_pipeline import MemoryPipelineService
from app.services.rebuild_service import MemoryRebuildService
from app.services.repositories import JobRepository, TranscriptRepository
from app.domain.models import TranscriptStatus
from app.worker.celery_app import celery_app


class BaseTask(Task):
    autoretry_for = (ConnectionError, TimeoutError)
    retry_backoff = True
    retry_jitter = True
    max_retries = get_settings().worker_max_retries


@celery_app.task(name="process_transcript", bind=True, base=BaseTask)
def process_transcript(self, transcript_id: str, job_id: str) -> None:
    settings = get_settings()
    container = build_container(settings)
    session = container.session_factory()
    transcript_uuid = UUID(transcript_id)
    job_uuid = UUID(job_id)
    try:
        jobs = JobRepository(session)
        transcripts = TranscriptRepository(session)
        jobs.mark_running(job_uuid, celery_task_id=self.request.id)
        session.commit()

        pipeline = MemoryPipelineService(
            session=session,
            llm=container.llm,
            storage=container.storage,
            redis_client=container.redis,
            lock_timeout=settings.worker_lock_timeout_seconds,
        )
        pipeline.process(transcript_uuid, job_uuid)
        session.commit()
    except AppError as exc:
        session.rollback()
        jobs = JobRepository(session)
        transcripts = TranscriptRepository(session)
        jobs.mark_failed(job_uuid, exc.message, exc.code)
        transcripts.mark_status(transcript_uuid, TranscriptStatus.failed, exc.message, exc.code)
        session.commit()
        raise
    except Exception as exc:
        session.rollback()
        jobs = JobRepository(session)
        transcripts = TranscriptRepository(session)
        jobs.mark_failed(job_uuid, str(exc))
        transcripts.mark_status(transcript_uuid, TranscriptStatus.failed, str(exc))
        session.commit()
        raise
    finally:
        session.close()


@celery_app.task(name="rebuild_memory", bind=True, base=BaseTask)
def rebuild_memory(self, job_id: str) -> None:
    settings = get_settings()
    container = build_container(settings)
    session = container.session_factory()
    job_uuid = UUID(job_id)
    try:
        jobs = JobRepository(session)
        jobs.mark_running(job_uuid, celery_task_id=self.request.id)
        session.commit()
        rebuild_service = MemoryRebuildService(
            session=session,
            llm=container.llm,
            storage=container.storage,
            redis_client=container.redis,
            lock_timeout=settings.worker_lock_timeout_seconds,
        )
        rebuild_service.rebuild(job_uuid)
        jobs.mark_succeeded(job_uuid)
        session.commit()
    except AppError as exc:
        session.rollback()
        jobs = JobRepository(session)
        jobs.mark_failed(job_uuid, exc.message, exc.code)
        session.commit()
        raise
    except Exception as exc:
        session.rollback()
        jobs = JobRepository(session)
        jobs.mark_failed(job_uuid, str(exc))
        session.commit()
        raise
    finally:
        session.close()
