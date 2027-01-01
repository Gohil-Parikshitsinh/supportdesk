import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKeyConstraint, Integer
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class UsageEvent(TenantOwnedMixin, Base):
    __tablename__ = "usage_events"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_usage_events_tenant_id"),
    )

    kind: Mapped[str] = mapped_column(nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default="now()"
    )
    # Phase 4: per-conversation token/tool-call accounting
    # (kind="llm_input_tokens"|"llm_output_tokens"|"tool_call",
    # quantity=count). NULL conversation_id is reserved for a future
    # non-conversation usage kind; every Phase 4 row sets it.
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    event_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
