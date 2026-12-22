import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant_secret import TenantSecret
from app.services.secrets.crypto import decrypt, encrypt, last_four


async def store_secret(
    session: AsyncSession, *, tenant_id: uuid.UUID, kind: str, value: str
) -> TenantSecret:
    """Encrypts `value` and stores it as a new tenant_secrets row (never
    updates in place -- a new secret gets a new ref, old refs still decrypt
    to their original value until the pointing row is repointed/deleted)."""
    secret = TenantSecret(
        tenant_id=tenant_id,
        kind=kind,
        ciphertext=encrypt(value),
        last_four=last_four(value),
    )
    session.add(secret)
    await session.flush()
    return secret


async def get_secret(session: AsyncSession, secret_id: uuid.UUID) -> TenantSecret | None:
    result = await session.execute(select(TenantSecret).where(TenantSecret.id == secret_id))
    return result.scalar_one_or_none()


async def decrypt_secret_ref(session: AsyncSession, secret_ref: str) -> str | None:
    """Looks up a tenant_secrets row by its string id (as stored in
    tools.secret_ref) and returns the decrypted plaintext, or None if the
    ref doesn't resolve (e.g. never set, or -- thanks to RLS -- belongs to
    another tenant and is invisible to this session)."""
    try:
        secret_id = uuid.UUID(secret_ref)
    except ValueError:
        return None
    secret = await get_secret(session, secret_id)
    if secret is None:
        return None
    return decrypt(secret.ciphertext)
