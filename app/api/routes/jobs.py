from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.api.schemas.transcripts import JobResponse
from app.services.transcript_service import TranscriptService

router = APIRouter(tags=["jobs"])


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(job_id: UUID, session: Session = Depends(get_session)) -> JobResponse:
    job = TranscriptService(session).get_job(job_id)
    return JobResponse(
        job_id=job.id,
        transcript_id=job.transcript_id,
        job_type=job.job_type.value,
        status=job.status.value,
        attempt_count=job.attempt_count,
        idempotency_key=job.idempotency_key,
        error_code=job.error_code,
        last_error=job.last_error,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )
