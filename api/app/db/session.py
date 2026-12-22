import uuid
from collections.abc import AsyncGenerator
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings


@lru_cache
def get_engine() -> AsyncEngine:
    """Engine for the unprivileged app role. Used by the API and workers."""
    return create_async_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def get_owner_engine() -> AsyncEngine:
    """Engine for the owner role. Used only for migrations/admin bootstrap scripts."""
    return create_async_engine(get_settings().database_owner_url, pool_pre_ping=True)


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(bind=get_engine(), expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yields a session with no tenant context set.

    Use only for unauthenticated endpoints and the auth step itself, which
    must run before a tenant is known. RLS being FORCED means any query
    against a tenant table here returns zero rows, which is the safe default.
    """
    session_factory = get_session_factory()
    async with session_factory() as session:
        yield session


async def set_tenant_context(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Scopes the current transaction to a tenant for RLS.

    SET LOCAL is transaction-scoped: it is automatically cleared when the
    transaction commits or rolls back, so it cannot leak across requests
    that share a pooled connection.
    """
    await session.execute(text("SET LOCAL app.tenant_id = :tenant_id"), {"tenant_id": str(tenant_id)})
