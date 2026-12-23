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

from collections.abc import Callable
from functools import lru_cache

from celery import Celery
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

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


def run_after_commit(session: AsyncSession, callback: Callable[[], None]) -> None:
    """W4A-003: registers `callback` to run once, immediately after
    `session`'s current transaction actually *commits* -- never before.

    Both webhook delivery and document ingestion used to enqueue their
    Celery task (`.delay()`/`.apply_async()`/`send_task()`) *before* the
    row the task needs to read (a `webhook_deliveries` row, a `documents`
    row) was committed -- the caller's own `session.commit()` ran
    strictly after the enqueue call returned, not before it. A worker
    that dequeues and starts immediately (plausible: Celery's broker is
    Redis, round-trip latency to it can easily beat a Postgres commit)
    opens its *own* session/connection and, under READ COMMITTED,
    genuinely cannot see a row from a transaction that hasn't committed
    yet -- the task then silently no-ops (`run_ingestion` returns early
    on `document is None`; `_deliver_once` returns `{"status": "skipped",
    ...}`) rather than erroring loudly, so the symptom in production is a
    delivery/ingestion that's stuck pending (or never retried) with
    nothing in the logs to explain why.

    A one-shot (`once=True`) listener on this specific `AsyncSession`
    instance's underlying sync `Session` (not the `Session` *class* --
    this must never fire for some unrelated later commit on the same
    session) via SQLAlchemy's own `after_commit` event -- `once=True`
    (not a hand-rolled `event.remove()` from inside the callback, which
    SQLAlchemy's dispatcher doesn't support: removing a listener while
    its own collection is mid-iteration raises `RuntimeError: deque
    mutated during iteration`) is the mechanism it exists for exactly
    this "run once, then forget" shape. Call this instead of enqueuing
    directly, right after `session.add(...)`/`session.flush()`, with
    everything the task needs already captured by value in `callback`'s
    closure (never a reference to an ORM attribute that could be
    expired/stale by the time this actually runs)."""
    event.listen(session.sync_session, "after_commit", lambda _session: callback(), once=True)
