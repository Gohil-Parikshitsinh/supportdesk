"""A Celery client used only to *enqueue* tasks from the API process.

Deliberately not an import of worker/worker/celery_app.py: the uv
workspace dependency direction is worker -> api (worker/pyproject.toml
depends on supportdesk-api; see docs/ARCHITECTURE.md), so api importing
the worker package would be a reverse/circular dependency at the Python
level even though neither pyproject.toml declares it. `send_task` by
string name needs no import of the task function or the worker's Celery
app -- just the same broker URL and the same task name the worker
registers it under.
"""

from functools import lru_cache

from celery import Celery

from app.core.config import get_settings

DELIVER_WEBHOOK_TASK_NAME = "supportdesk.deliver_webhook"


@lru_cache
def get_celery_client() -> Celery:
    settings = get_settings()
    return Celery("supportdesk_api_client", broker=settings.redis_url, backend=settings.redis_url)


def enqueue_deliver_webhook(
    *, countdown: float | None = None, **kwargs: object
) -> None:
    get_celery_client().send_task(
        DELIVER_WEBHOOK_TASK_NAME, kwargs=kwargs, countdown=countdown
    )
