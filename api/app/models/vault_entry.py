"""Phase 5: the encrypted PII vault. See `app/guardrails/vault.py` and
docs/DECISIONS.md P5-002/P5-004 for why this is scoped per-tenant (not
per-conversation, despite the prompt's "per-conversation vault" framing)
-- the frozen `Guardrails.guard_input(tenant_id, text)` protocol
signature never receives a `conversation_id`, so per-conversation scoping
isn't representable here without changing a file outside this phase's
file areas (`app/agent/graph.py` / `app/services/conversations/service.py`).

A tenant-scoped vault is a strict superset of "placeholders stay
consistent within a conversation" (the same real value always gets the
same placeholder for that tenant, which trivially also holds within any
one conversation) and preserves the one security property that matters
cross-tenant: tenant A never sees, nor can decrypt, tenant B's vault
entries (enforced by RLS, like every other tenant-owned table).
"""

from sqlalchemy import ForeignKeyConstraint, Index, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class VaultEntry(TenantOwnedMixin, Base):
    __tablename__ = "vault_entries"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_vault_entries_tenant_id"),
        # One placeholder number per (tenant, pii_type, raw value) --
        # the same phone number always gets the same placeholder; a
        # different phone number of the same type gets the next number.
        UniqueConstraint(
            "tenant_id", "pii_type", "value_hash", name="uq_vault_entries_tenant_type_hash"
        ),
        UniqueConstraint(
            "tenant_id", "pii_type", "placeholder_index", name="uq_vault_entries_tenant_placeholder"
        ),
        Index("ix_vault_entries_tenant_type", "tenant_id", "pii_type"),
    )

    pii_type: Mapped[str] = mapped_column(Text, nullable=False)
    # sha256 hex digest of the raw value -- never the raw value itself in
    # a plain (unencrypted) column; used only to look up "have we already
    # vaulted this exact value" without decrypting anything.
    value_hash: Mapped[str] = mapped_column(Text, nullable=False)
    placeholder_index: Mapped[int] = mapped_column(nullable=False)
    # Fernet ciphertext (app/services/secrets/crypto.py) of the raw PII
    # value -- the only place the real value is ever stored at rest.
    ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
