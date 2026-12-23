import uuid
from typing import Any

from sqlalchemy import Boolean, ForeignKeyConstraint, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class Message(TenantOwnedMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_messages_tenant_id"),
        ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name="fk_messages_conversation_id",
            ondelete="CASCADE",
        ),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # A JSONB *array* of citation objects ({chunk_id, document_id, label}
    # -- see docs/CONTRACTS.md "Phase 1: citation shape"), despite the
    # singular field name (matches the Phase 0 schema this table was
    # created with).
    citations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    masked: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # Phase 4: the client-supplied idempotency key for a chat turn (see
    # docs/CONTRACTS.md "Phase 4: chat APIs") -- a second
    # POST /v1/chat/messages (or WS user.message) with the same
    # conversation_id + client_msg_id returns the stored TurnResult
    # instead of re-running the agent graph. NULL for a human/system
    # message, which has no client_msg_id of its own.
    client_msg_id: Mapped[str | None] = mapped_column(Text)
    # The AgentEvent list for this turn (only ever set on an assistant
    # message), shown as the step timeline in the playground/transcript.
    steps: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # The rest of TurnResult that isn't already a column elsewhere (only
    # ever set on an assistant message) -- lets a replayed
    # POST /v1/chat/messages (same client_msg_id) reconstruct the exact
    # TurnResult it returned the first time, not an approximation.
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    grounding_score: Mapped[float | None] = mapped_column(Numeric(4, 3))
    handed_off: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    handoff_reason: Mapped[str | None] = mapped_column(Text)
