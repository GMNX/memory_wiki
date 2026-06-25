from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.models import JobStatus, JobType, ProcessingJob, Transcript, TranscriptStatus


class TranscriptRepository:
    def __init__(self, session: Session):
        self.session = session

    def create(self, payload: dict, content_hash: str) -> Transcript:
        transcript = Transcript(payload=payload, content_hash=content_hash, status=TranscriptStatus.pending)
        self.session.add(transcript)
        self.session.flush()
        return transcript

    def get(self, transcript_id: uuid.UUID) -> Transcript | None:
        return self.session.get(Transcript, transcript_id)

    def mark_status(
        self,
        transcript_id: uuid.UUID,
        status: TranscriptStatus,
        last_error: str | None = None,
        error_code: str | None = None,
    ) -> Transcript:
        transcript = self.session.get(Transcript, transcript_id)
        if not transcript:
            raise ValueError("Transcript not found")
        transcript.status = status
        transcript.last_error = last_error
        transcript.error_code = error_code
        transcript.updated_at = datetime.now(UTC)
        self.session.flush()
        return transcript

    def find_processed_by_hash(self, content_hash: str) -> Transcript | None:
        stmt = select(Transcript).where(
            Transcript.content_hash == content_hash, Transcript.status == TranscriptStatus.processed
        ).order_by(Transcript.ingested_at.asc(), Transcript.id.asc())
        return self.session.execute(stmt).scalars().first()

    def exists_processed_by_hash(self, content_hash: str) -> bool:
        stmt = select(Transcript.id).where(
            Transcript.content_hash == content_hash,
            Transcript.status == TranscriptStatus.processed,
        ).limit(1)
        return self.session.execute(stmt).first() is not None

    def report_duplicate_processed_hashes(self) -> list[dict]:
        rows = self.session.execute(
            select(Transcript.content_hash).where(Transcript.status == TranscriptStatus.processed)
        ).scalars().all()
        counts: dict[str, int] = {}
        for content_hash in rows:
            counts[content_hash] = counts.get(content_hash, 0) + 1
        return [
            {"content_hash": content_hash, "processed_count": count}
            for content_hash, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            if count > 1
        ]

    def list_processed_ordered(self) -> list[Transcript]:
        stmt = select(Transcript).where(Transcript.status == TranscriptStatus.processed).order_by(Transcript.ingested_at.asc())
        return list(self.session.execute(stmt).scalars())


class JobRepository:
    def __init__(self, session: Session):
        self.session = session

    def create(self, transcript_id: uuid.UUID | None, idempotency_key: str, job_type: JobType = JobType.memory_extraction) -> ProcessingJob:
        job = ProcessingJob(
            transcript_id=transcript_id,
            job_type=job_type,
            status=JobStatus.queued,
            idempotency_key=idempotency_key,
        )
        self.session.add(job)
        self.session.flush()
        return job

    def get(self, job_id: uuid.UUID) -> ProcessingJob | None:
        return self.session.get(ProcessingJob, job_id)

    def get_for_transcript_and_key(self, transcript_id: uuid.UUID, idempotency_key: str) -> ProcessingJob | None:
        stmt = select(ProcessingJob).where(
            ProcessingJob.transcript_id == transcript_id, ProcessingJob.idempotency_key == idempotency_key
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def mark_running(self, job_id: uuid.UUID, celery_task_id: str | None = None) -> ProcessingJob:
        job = self.session.get(ProcessingJob, job_id)
        if not job:
            raise ValueError("Job not found")
        job.status = JobStatus.running
        job.started_at = datetime.now(UTC)
        job.attempt_count += 1
        if celery_task_id:
            job.celery_task_id = celery_task_id
        self.session.flush()
        return job

    def set_celery_task_id(self, job_id: uuid.UUID, celery_task_id: str) -> ProcessingJob:
        job = self.session.get(ProcessingJob, job_id)
        if not job:
            raise ValueError("Job not found")
        job.celery_task_id = celery_task_id
        self.session.flush()
        return job

    def mark_succeeded(self, job_id: uuid.UUID) -> ProcessingJob:
        job = self.session.get(ProcessingJob, job_id)
        if not job:
            raise ValueError("Job not found")
        job.status = JobStatus.succeeded
        job.finished_at = datetime.now(UTC)
        job.last_error = None
        job.error_code = None
        self.session.flush()
        return job

    def mark_failed(self, job_id: uuid.UUID, error: str, error_code: str | None = None) -> ProcessingJob:
        job = self.session.get(ProcessingJob, job_id)
        if not job:
            raise ValueError("Job not found")
        job.status = JobStatus.failed
        job.finished_at = datetime.now(UTC)
        job.last_error = error
        job.error_code = error_code
        self.session.flush()
        return job
