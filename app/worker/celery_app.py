from app.core.config import get_settings
from app.clients.queue import build_celery

celery_app = build_celery(get_settings())

from app.worker import tasks  # noqa: E402,F401

