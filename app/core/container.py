from __future__ import annotations

from dataclasses import dataclass

from redis import Redis

from app.clients.openai_client import OpenAIClient
from app.clients.queue import build_celery
from app.clients.storage import MemoryStorage
from app.core.config import Settings
from app.core.database import Base, build_session_factory
from app.services.extraction_tools import ExtractionToolService


@dataclass(slots=True)
class Container:
    settings: Settings
    engine: object
    session_factory: object
    redis: Redis
    storage: MemoryStorage
    llm: OpenAIClient
    celery_app: object

    def init_resources(self) -> None:
        Base.metadata.create_all(self.engine)
        self.storage.ensure_bucket()


def build_container(settings: Settings) -> Container:
    engine, session_factory = build_session_factory(settings)
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    storage = MemoryStorage(settings)
    llm = OpenAIClient(settings, tool_service=ExtractionToolService(storage))
    celery_app = build_celery(settings)
    return Container(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        redis=redis_client,
        storage=storage,
        llm=llm,
        celery_app=celery_app,
    )
