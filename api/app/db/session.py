import uuid
from collections.abc import AsyncGenerator
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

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
    """Yields a session scoped to a single request/transaction.

    No tenant context is set yet when this first yields -- use only for
    unauthenticated endpoints and the auth step itself, which must run
    before a tenant is known. RLS being FORCED means any query against a
    tenant table here returns zero rows, which is the safe default.

    FastAPI caches a dependency's result per request, so a route that
    depends on both get_current_auth (which also depends on get_db) and
    get_db directly receives the *same* session/connection/transaction --
    the SET LOCAL app.tenant_id that auth applies is still in effect. The
    transaction is committed once here, after the whole request completes,
    specifically so that commit (which would clear a SET LOCAL) never
    happens mid-request.
    """
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def set_tenant_context(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Scopes the current transaction to a tenant for RLS.

    set_config(..., is_local=true) behaves like SET LOCAL (transaction
    scoped: cleared on commit/rollback, so it cannot leak across requests
    that share a pooled connection) but, unlike the SET statement, accepts
    a bound parameter rather than requiring a literal spliced into the SQL
    text.
    """
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": str(tenant_id)},
    )
