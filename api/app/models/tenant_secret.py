from sqlalchemy import ForeignKeyConstraint, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class TenantSecret(TenantOwnedMixin, Base):
    """Fernet-encrypted secret storage (Phase 2: config + tools).

    `tools.secret_ref` stores the string id of a row here (set via
    PUT /v1/tools/{id}/secret). Webhook endpoint signing secrets are
    stored directly, encrypted, in `webhook_endpoints.secret` instead --
    they are 1:1 with their own row and never re-pointed at a different
    secret, so the extra indirection isn't needed there.

    The plaintext value is NEVER stored, logged, or returned by any
    endpoint -- only `last_four` (for operator recognition, same pattern
    as api_keys.key_prefix) and a decrypt-on-demand path used solely by
    `call_tool` (app/services/tools/client.py).
    """

    __tablename__ = "tenant_secrets"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_tenant_secrets_tenant_id"),
    )

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    last_four: Mapped[str] = mapped_column(Text, nullable=False)
