import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    default_scopes_for_key,
    generate_api_key,
    hash_api_key,
    key_display_prefix,
)
from app.models.api_key import ApiKey


async def issue_api_key(
    session: AsyncSession, *, tenant_id: uuid.UUID, name: str, admin: bool
) -> tuple[ApiKey, str]:
    """Creates an API key row and returns (row, plaintext_key).

    The plaintext key is never stored or logged -- only its SHA-256 hash
    and a short display prefix (see docs/DECISIONS.md D-003). Callers must
    return the plaintext key to the caller now; it cannot be recovered
    afterwards.
    """
    raw_key = generate_api_key(admin=admin)
    api_key = ApiKey(
        tenant_id=tenant_id,
        name=name,
        key_prefix=key_display_prefix(raw_key),
        key_hash=hash_api_key(raw_key),
        scopes=default_scopes_for_key(raw_key),
    )
    session.add(api_key)
    await session.flush()
    return api_key, raw_key


async def list_api_keys(session: AsyncSession) -> list[ApiKey]:
    result = await session.execute(select(ApiKey).order_by(ApiKey.created_at.desc()))
    return list(result.scalars().all())


async def get_api_key(session: AsyncSession, key_id: uuid.UUID) -> ApiKey | None:
    result = await session.execute(select(ApiKey).where(ApiKey.id == key_id))
    return result.scalar_one_or_none()


async def revoke_api_key(session: AsyncSession, api_key: ApiKey) -> None:
    api_key.revoked_at = func.now()
    await session.flush()
