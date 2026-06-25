from celery import Celery

from app.core.config import Settings


def build_celery(settings: Settings) -> Celery:
    celery = Celery("memory_wiki", broker=settings.redis_url, backend=settings.redis_url)
    celery.conf.update(
        task_default_queue="memory-wiki",
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
    )
    return celery

