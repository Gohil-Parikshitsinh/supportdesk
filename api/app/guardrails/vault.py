"""`VaultService`: the encrypted PII vault. See `app/models/vault_entry.py`
for why this is scoped per-tenant rather than per-conversation (a
documented `Guardrails` protocol limitation, docs/DECISIONS.md P5-002).

Every method opens and commits its own short transaction, same pattern as
`app/contracts/handoff.py::DbHandoffService` (Phase 4) -- the `Guardrails`
protocol methods that call into this (`guard_input`/`mask_for_logs`) don't
receive a `session` either.
"""

import hashlib
import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy import text as sa_text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_session_factory, set_tenant_context
from app.models.vault_entry import VaultEntry
from app.services.secrets.crypto import decrypt, encrypt

SessionFactory = Callable[[], AsyncSession] | async_sessionmaker[AsyncSession]


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def placeholder_for(pii_type: str, index: int) -> str:
    return f"<{pii_type.upper()}_{index}>"


class VaultService:
    def __init__(self, session_factory: SessionFactory | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    async def get_or_create_placeholder(
        self, tenant_id: uuid.UUID, pii_type: str, raw_value: str
    ) -> str:
        """Returns the stable `<TYPE_N>` placeholder for `raw_value` under
        this tenant, creating a new vault entry (encrypting `raw_value`)
        the first time this exact value is seen. Idempotent and safe
        under concurrent first-use (a unique-constraint race on either
        key just re-reads the row the other request inserted)."""
        value_hash = _hash(raw_value)
        async with self._session_factory() as session:
            await set_tenant_context(session, tenant_id)

            existing = await session.execute(
                select(VaultEntry).where(
                    VaultEntry.tenant_id == tenant_id,
                    VaultEntry.pii_type == pii_type,
                    VaultEntry.value_hash == value_hash,
                )
            )
            row = existing.scalar_one_or_none()
            if row is not None:
                return placeholder_for(pii_type, row.placeholder_index)

            # W4A-006: "count existing rows, then insert count+1" is a
            # classic read-then-write race -- two concurrent first-uses
            # of two *different* raw values for the same (tenant,
            # pii_type) can both read the same count and both try to
            # insert the same placeholder_index. The IntegrityError
            # recovery below only re-reads by *this* request's own
            # value_hash, which only helps the "same value raced twice"
            # case (the other request's row has a different hash, so
            # that re-read finds nothing and the exception would
            # propagate) -- it never actually re-allocates a fresh index
            # for the index-collision case. A transaction-scoped Postgres
            # advisory lock, keyed by (tenant_id, pii_type), serializes
            # the count-then-insert critical section across every
            # concurrent allocation for that pair; it's released
            # automatically at this transaction's commit/rollback, no
            # explicit unlock needed. Taken only here (never for the
            # pure-read fast path above) so unrelated/already-vaulted
            # lookups never contend on it.
            await session.execute(
                sa_text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
                {"lock_key": f"vault_index:{tenant_id}:{pii_type}"},
            )
            # Another request may have inserted this exact value while
            # this one waited for the lock -- re-check before allocating
            # a new index for a value that's now already vaulted.
            existing_after_lock = await session.execute(
                select(VaultEntry).where(
                    VaultEntry.tenant_id == tenant_id,
                    VaultEntry.pii_type == pii_type,
                    VaultEntry.value_hash == value_hash,
                )
            )
            row_after_lock = existing_after_lock.scalar_one_or_none()
            if row_after_lock is not None:
                return placeholder_for(pii_type, row_after_lock.placeholder_index)

            count_result = await session.execute(
                select(VaultEntry).where(
                    VaultEntry.tenant_id == tenant_id, VaultEntry.pii_type == pii_type
                )
            )
            next_index = len(count_result.scalars().all()) + 1

            entry = VaultEntry(
                tenant_id=tenant_id,
                pii_type=pii_type,
                value_hash=value_hash,
                placeholder_index=next_index,
                ciphertext=encrypt(raw_value),
            )
            session.add(entry)
            try:
                await session.commit()
            except IntegrityError:
                # Lost a race with a concurrent first-use of the same
                # value (or the same next placeholder index) -- the other
                # request's row is now committed; re-read it rather than
                # erroring the turn out.
                await session.rollback()
                await set_tenant_context(session, tenant_id)
                existing = await session.execute(
                    select(VaultEntry).where(
                        VaultEntry.tenant_id == tenant_id,
                        VaultEntry.pii_type == pii_type,
                        VaultEntry.value_hash == value_hash,
                    )
                )
                row = existing.scalar_one_or_none()
                if row is not None:
                    return placeholder_for(pii_type, row.placeholder_index)
                raise
            return placeholder_for(pii_type, next_index)

    async def resolve(self, tenant_id: uuid.UUID, placeholder: str) -> str | None:
        """Decrypts `placeholder` (e.g. `"<PHONE_IN_1>"`) back to its real
        value for this tenant. Not currently called from the live agent
        turn (see docs/ARCHITECTURE.md "Known protocol gap" / P5-004) --
        exercised directly by `api/tests/guardrails/test_vault.py` and
        ready for a future tool-calling integration."""
        parsed = _parse_placeholder(placeholder)
        if parsed is None:
            return None
        pii_type, index = parsed
        async with self._session_factory() as session:
            await set_tenant_context(session, tenant_id)
            result = await session.execute(
                select(VaultEntry).where(
                    VaultEntry.tenant_id == tenant_id,
                    VaultEntry.pii_type == pii_type,
                    VaultEntry.placeholder_index == index,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                return None
            return decrypt(row.ciphertext)


def _parse_placeholder(placeholder: str) -> tuple[str, int] | None:
    if not (placeholder.startswith("<") and placeholder.endswith(">")):
        return None
    inner = placeholder[1:-1]
    type_part, _, index_part = inner.rpartition("_")
    if not type_part or not index_part.isdigit():
        return None
    return type_part.lower(), int(index_part)
