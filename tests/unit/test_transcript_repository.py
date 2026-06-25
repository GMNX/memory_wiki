from pathlib import Path
import uuid

from app.core.config import Settings
from app.core.database import Base, build_session_factory
from app.domain.models import TranscriptStatus
from app.services.repositories import TranscriptRepository


def build_test_session():
    db_path = Path(f"/tmp/memory-wiki-repo-{uuid.uuid4()}.db")
    settings = Settings(
        DATABASE_URL=f"sqlite:///{db_path}",
        REDIS_URL="redis://localhost:6379/0",
        MINIO_ENDPOINT="http://minio:9000",
        MINIO_ACCESS_KEY="x",
        MINIO_SECRET_KEY="x",
        MINIO_BUCKET="memory-wiki-test",
        OPENAI_API_KEY="test",
    )
    engine, session_factory = build_session_factory(settings)
    Base.metadata.create_all(engine)
    return session_factory()


def test_find_processed_by_hash_returns_earliest_processed_row():
    session = build_test_session()
    try:
        repo = TranscriptRepository(session)
        first = repo.create({"conversation": [{"speaker": "alice", "text": "hello"}]}, "same-hash")
        second = repo.create({"conversation": [{"speaker": "alice", "text": "hello again"}]}, "same-hash")
        repo.mark_status(first.id, TranscriptStatus.processed)
        repo.mark_status(second.id, TranscriptStatus.processed)

        found = repo.find_processed_by_hash("same-hash")

        assert found is not None
        assert found.id == first.id
        assert repo.exists_processed_by_hash("same-hash") is True
    finally:
        session.close()
