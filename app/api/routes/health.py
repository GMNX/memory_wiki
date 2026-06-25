from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_session
from app.core.container import Container

router = APIRouter(tags=["health"])


@router.get("/health/live")
def live() -> dict:
    return {"status": "ok"}


@router.get("/health/ready")
def ready(session: Session = Depends(get_session), container: Container = Depends(get_container)) -> dict:
    session.execute(text("SELECT 1"))
    container.redis.ping()
    container.storage.readiness_check()
    return {"status": "ready"}

