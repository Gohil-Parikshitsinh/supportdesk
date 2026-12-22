import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Enum, ForeignKeyConstraint, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class ActionVerdict(enum.StrEnum):
    allow = "allow"
    deny = "deny"
    escalate = "escalate"


action_verdict_enum = Enum(ActionVerdict, name="action_verdict", native_enum=True)


class Action(TenantOwnedMixin, Base):
    __tablename__ = "actions"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_actions_tenant_id"),
        ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name="fk_actions_conversation_id",
            ondelete="CASCADE",
        ),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    tool_name: Mapped[str] = mapped_column(nullable=False)
    args: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    verdict: Mapped[ActionVerdict] = mapped_column(action_verdict_enum, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Phase 4: conversation_id + client_msg_id + tool_name (see
    # docs/CONTRACTS.md "Phase 4: idempotency"). NULL for an action a
    # verdict other than allow never attempted to execute more than once
    # anyway; only an *allow* verdict's row sets this, so
    # `services/conversations/service.py` can look up "did this exact
    # tool call already run for this turn?" before ever calling
    # `call_tool` again.
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    # The client_msg_id of the turn that produced this action (every
    # action row sets this, regardless of verdict) -- lets a replayed
    # POST /v1/chat/messages with the same client_msg_id reconstruct this
    # turn's full TurnResult.actions without re-running the agent.
    client_msg_id: Mapped[str | None] = mapped_column(Text, index=True)
