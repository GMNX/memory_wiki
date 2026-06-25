from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.domain.models import JobType
from app.core.errors import NotFoundError
from app.services.repositories import JobRepository, TranscriptRepository


class TranscriptService:
    def __init__(self, session: Session):
        self.session = session
        self.transcripts = TranscriptRepository(session)
        self.jobs = JobRepository(session)

    @staticmethod
    def compute_hash(payload: dict) -> str:
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(body).hexdigest()

    def ingest(self, payload: dict) -> tuple[uuid.UUID, uuid.UUID, str]:
        content_hash = self.compute_hash(payload)
        transcript = self.transcripts.create(payload=payload, content_hash=content_hash)
        idempotency_key = f"{transcript.id}:{content_hash}"
        job = self.jobs.create(transcript_id=transcript.id, idempotency_key=idempotency_key)
        self.session.flush()
        return transcript.id, job.id, content_hash

    def queue_rebuild(self) -> uuid.UUID:
        idempotency_key = f"rebuild:{datetime.now(UTC).isoformat()}"
        job = self.jobs.create(transcript_id=None, idempotency_key=idempotency_key, job_type=JobType.memory_rebuild)
        self.session.flush()
        return job.id

    def report_duplicate_processed_hashes(self) -> list[dict]:
        return self.transcripts.report_duplicate_processed_hashes()

    def get_transcript(self, transcript_id: uuid.UUID):
        transcript = self.transcripts.get(transcript_id)
        if not transcript:
            raise NotFoundError(f"Transcript '{transcript_id}' not found")
        return transcript

    def get_job(self, job_id: uuid.UUID):
        job = self.jobs.get(job_id)
        if not job:
            raise NotFoundError(f"Job '{job_id}' not found")
        return job
