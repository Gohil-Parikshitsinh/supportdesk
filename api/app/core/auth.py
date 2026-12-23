import secrets
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Header
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import hash_api_key
from app.db.session import get_db, set_tenant_context


@dataclass(frozen=True)
class AuthContext:
    key_id: uuid.UUID
    tenant_id: uuid.UUID
    scopes: list[str]


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError(401, "unauthorized", "Missing or malformed Authorization header")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise AppError(401, "unauthorized", "Missing bearer token")
    return token


async def get_current_auth(
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db),
) -> AuthContext:
    """Resolves an API key to its tenant and sets RLS context for the request.

    Runs resolve_api_key() (see docs/DECISIONS.md D-001) while no
    app.tenant_id is set yet -- this is the one step of the request that
    must cross tenant boundaries, and it is narrowed to a single
    SECURITY DEFINER lookup rather than any broader bypass.
    """
    raw_key = _extract_bearer_token(authorization)
    key_hash = hash_api_key(raw_key)

    result = await session.execute(
        text("SELECT key_id, tenant_id, scopes, revoked_at FROM resolve_api_key(:key_hash)"),
        {"key_hash": key_hash},
    )
    row = result.mappings().first()

    if row is None:
        raise AppError(401, "unauthorized", "Invalid API key")
    if row["revoked_at"] is not None:
        raise AppError(401, "unauthorized", "API key has been revoked")

    tenant_id = row["tenant_id"]
    await set_tenant_context(session, tenant_id)

    await session.execute(
        text("UPDATE api_keys SET last_used_at = now() WHERE id = :id"),
        {"id": row["key_id"]},
    )
    # No commit here: SET LOCAL is transaction-scoped, so committing now
    # would clear app.tenant_id before the route handler runs its own
    # queries. get_db() commits once, after the whole request completes.

    return AuthContext(
        key_id=row["key_id"], tenant_id=tenant_id, scopes=list(row["scopes"] or [])
    )


def require_scope(
    scope: str,
) -> Callable[[AuthContext], Coroutine[Any, Any, AuthContext]]:
    """Dependency factory: raises 403 if the authenticated key lacks `scope`."""

    async def _dependency(auth: AuthContext = Depends(get_current_auth)) -> AuthContext:
        if scope not in auth.scopes:
            raise AppError(
                403,
                "forbidden",
                f"API key is missing required scope: {scope}",
                details={"required_scope": scope, "scopes": auth.scopes},
            )
        return auth

    return _dependency


async def require_platform_admin(authorization: str | None = Header(default=None)) -> None:
    """Dependency for the one endpoint gated by a platform operator secret
    rather than a tenant API key (POST /v1/admin/tenants). See
    docs/DECISIONS.md D-002.
    """
    token = _extract_bearer_token(authorization)
    expected = get_settings().platform_admin_token
    if not secrets.compare_digest(token, expected):
        raise AppError(401, "unauthorized", "Invalid platform admin token")
