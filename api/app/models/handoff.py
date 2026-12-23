import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKeyConstraint, Numeric, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class HandoffStatus(enum.StrEnum):
    """Phase 5: the handoff lifecycle -- see docs/ARCHITECTURE.md "Phase 5:
    Guardrails and handoff" for the full state diagram (bot -> open ->
    claimed -> resolved -> bot/closed)."""

    open = "open"
    claimed = "claimed"
    resolved = "resolved"


handoff_status_enum = Enum(HandoffStatus, name="handoff_status", native_enum=True)


class Handoff(TenantOwnedMixin, Base):
    __tablename__ = "handoffs"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_handoffs_tenant_id"),
        ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name="fk_handoffs_conversation_id",
            ondelete="CASCADE",
        ),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    # Phase 4 default (`DbHandoffService`) stored the long summary text in
    # this column (see its own docstring -- it never had a separate
    # `summary` column to put it in). Phase 5's `reason` is the short,
    # human-scannable reason the contract's inbox list shows
    # (e.g. "Escalation topic matched: symptoms"); `summary` (below) is the
    # longer context blurb the agent graph's `handoff_node` already builds.
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    assigned_to: Mapped[str | None] = mapped_column()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # --- Phase 5 columns (see alembic/versions/*_phase5_handoff_columns.py) ---
    status: Mapped[HandoffStatus] = mapped_column(
        handoff_status_enum, nullable=False, server_default=HandoffStatus.open.value
    )
    summary: Mapped[str | None] = mapped_column(Text)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
