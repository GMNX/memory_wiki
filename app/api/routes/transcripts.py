from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.schemas.transcripts import TranscriptAcceptedResponse, TranscriptResponse
from app.api.deps import get_container, get_session
from app.core.container import Container
from app.services.transcript_service import TranscriptService

router = APIRouter(tags=["transcripts"])


@router.post("/transcripts", response_model=TranscriptAcceptedResponse, status_code=status.HTTP_202_ACCEPTED)
def create_transcript(
    payload: dict,
    response: Response,
    session: Session = Depends(get_session),
    container: Container = Depends(get_container),
) -> TranscriptAcceptedResponse:
    if not isinstance(payload, dict):
        raise ValueError("Transcript payload must be a JSON object")

    service = TranscriptService(session)
    transcript_id, job_id, _content_hash = service.ingest(payload)
    session.commit()
    task = container.celery_app.send_task("process_transcript", kwargs={"transcript_id": str(transcript_id), "job_id": str(job_id)})
    service.jobs.set_celery_task_id(job_id, task.id)
    response.headers["location"] = f"/transcripts/{transcript_id}"
    return TranscriptAcceptedResponse(transcript_id=transcript_id, status="pending", job_id=job_id)


@router.get("/transcripts/{transcript_id}", response_model=TranscriptResponse)
def get_transcript(transcript_id: UUID, session: Session = Depends(get_session)) -> TranscriptResponse:
    transcript = TranscriptService(session).get_transcript(transcript_id)
    return TranscriptResponse(
        transcript_id=transcript.id,
        status=transcript.status.value,
        content_hash=transcript.content_hash,
        payload=transcript.payload,
        error_code=transcript.error_code,
        last_error=transcript.last_error,
        ingested_at=transcript.ingested_at,
        updated_at=transcript.updated_at,
    )
