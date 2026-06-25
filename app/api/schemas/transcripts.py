from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class TranscriptAcceptedResponse(BaseModel):
    transcript_id: UUID
    status: str
    job_id: UUID


class TranscriptResponse(BaseModel):
    transcript_id: UUID
    status: str
    content_hash: str
    payload: dict
    error_code: str | None
    last_error: str | None
    ingested_at: datetime
    updated_at: datetime


class JobResponse(BaseModel):
    job_id: UUID
    transcript_id: UUID | None
    job_type: str
    status: str
    attempt_count: int
    idempotency_key: str
    error_code: str | None
    last_error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class RebuildAcceptedResponse(BaseModel):
    job_id: UUID
    status: str
