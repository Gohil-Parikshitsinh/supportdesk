from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The top-level tenant entity. Not itself tenant-owned (has no tenant_id)."""

    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(nullable=False)
    slug: Mapped[str] = mapped_column(nullable=False, unique=True, index=True)
    status: Mapped[str] = mapped_column(nullable=False, server_default="active")
    plan: Mapped[str] = mapped_column(nullable=False, server_default="trial")
