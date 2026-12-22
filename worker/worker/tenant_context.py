import asyncio
import functools
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from app.db.session import get_session_factory, set_tenant_context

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
    """

    @functools.wraps(func)
    def wrapper(*args: Any, tenant_id: str, **kwargs: Any) -> Any:
        async def _run() -> Any:
            session_factory = get_session_factory()
            async with session_factory() as session:
                try:
                    await set_tenant_context(session, uuid.UUID(str(tenant_id)))
                    result = await func(session, *args, tenant_id=tenant_id, **kwargs)
                    await session.commit()
                    return result
                except Exception:
                    await session.rollback()
                    raise

        return asyncio.run(_run())

    return wrapper
