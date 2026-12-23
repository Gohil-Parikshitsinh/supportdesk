from app.core.config import get_settings
from celery import Celery

settings = get_settings()

celery_app = Celery(
    "supportdesk_worker",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
)

celery_app.autodiscover_tasks(["worker"])

# autodiscover_tasks() only imports `worker.tasks` (Celery's default
# per-package module name); webhook_tasks.py (Phase 2) needs an explicit
# import here to register `supportdesk.deliver_webhook`.
# Phase 5: usage_tasks.py (`supportdesk.rollup_usage_daily`) -- same
# reason as webhook_tasks.py above.
from worker import (
    usage_tasks,  # noqa: F401
    webhook_tasks,  # noqa: F401
)
