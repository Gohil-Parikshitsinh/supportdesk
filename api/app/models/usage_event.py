from datetime import datetime

from sqlalchemy import DateTime, ForeignKeyConstraint, Integer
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
