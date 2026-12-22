from typing import Any

from sqlalchemy import Boolean, ForeignKeyConstraint, Index, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class TenantConfig(TenantOwnedMixin, Base):
    __tablename__ = "tenant_configs"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_tenant_configs_tenant_id"),
        Index(
            "uq_tenant_configs_one_active_per_tenant",
            "tenant_id",
            unique=True,
            postgresql_where="is_active = true",
        ),
    )

    version: Mapped[int] = mapped_column(Integer, nullable=False)
    yaml_text: Mapped[str] = mapped_column(Text, nullable=False)
    parsed: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_by: Mapped[str | None] = mapped_column(Text)
