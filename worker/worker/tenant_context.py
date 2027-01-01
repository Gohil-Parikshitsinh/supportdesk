import asyncio
import functools
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from app.db.session import get_engine, get_session_factory, set_tenant_context

F = TypeVar("F", bound=Callable[..., Awaitable[Any]])


def with_tenant_context(func: F) -> Callable[..., Any]:
    """Decorator for Celery tasks that need tenant-scoped DB access.

    The wrapped function must be `async def f(session: AsyncSession, *,
    tenant_id: str, ...)`. Every task payload defined in
    app/schemas/contracts.py carries a tenant_id, matching this contract.

    Mirrors the API's request-scoped auth dependency: SET LOCAL
    app.tenant_id inside a single transaction, then PostgreSQL RLS does
    the rest -- the task body never needs to filter by tenant_id itself.

    Synchronous wrapper because Celery tasks are plain sync callables;
    it runs the async body via asyncio.run in a fresh event loop per
    task invocation (no event loop is shared across tasks/workers).

    Phase 2 addendum (see docs/DECISIONS.md P2-*): `get_engine()`'s
    AsyncEngine/pool is a process-wide `@lru_cache` singleton (shared with
    the API -- app/db/session.py), but asyncpg connections are bound to
    the event loop they were opened on. A long-lived Celery worker process
    (e.g. `deliver_webhook` running repeatedly as retries get scheduled)
    calls this wrapper many times, each via a *new* `asyncio.run()` / event
    loop -- so a connection pooled during one task's loop would otherwise
    get handed to a later task's different loop and fail with "Future
    attached to a different loop". Disposing the engine's pool at the end
    of every task forces the next task to open fresh connections on its
    own loop; it costs a new connection per task instead of a warm pool,
    which is an acceptable trade for Celery's own per-task event loop
    model, not a regression this phase introduced.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, tenant_id: str, **kwargs: Any) -> Any:
        async def _run() -> Any:
            session_factory = get_session_factory()
            try:
                async with session_factory() as session:
                    try:
                        await set_tenant_context(session, uuid.UUID(str(tenant_id)))
                        result = await func(session, *args, tenant_id=tenant_id, **kwargs)
                        await session.commit()
                        return result
                    except Exception:
                        await session.rollback()
                        raise
            finally:
                await get_engine().dispose()

        return asyncio.run(_run())

    return wrapper
