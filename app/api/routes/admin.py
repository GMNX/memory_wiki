from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_session
from app.api.schemas.transcripts import RebuildAcceptedResponse
from app.core.container import Container
from app.services.transcript_service import TranscriptService

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/memory/rebuild", response_model=RebuildAcceptedResponse, status_code=status.HTTP_202_ACCEPTED)
def rebuild_memory(session: Session = Depends(get_session), container: Container = Depends(get_container)) -> RebuildAcceptedResponse:
    service = TranscriptService(session)
    job_id = service.queue_rebuild()
    session.commit()
    task = container.celery_app.send_task("rebuild_memory", kwargs={"job_id": str(job_id)})
    service.jobs.set_celery_task_id(job_id, task.id)
    return RebuildAcceptedResponse(job_id=job_id, status="queued")
