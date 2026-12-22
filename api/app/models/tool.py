from typing import Any

from sqlalchemy import Boolean, ForeignKeyConstraint, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class Tool(TenantOwnedMixin, Base):
    __tablename__ = "tools"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_tools_tenant_id"),
    )

    name: Mapped[str] = mapped_column(nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str] = mapped_column(nullable=False)
    path: Mapped[str] = mapped_column(nullable=False)
    input_schema: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    base_url: Mapped[str] = mapped_column(nullable=False)
    secret_ref: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # Set by POST /v1/tools/import to the spec source (its URL, or
    # "inline" for a pasted spec) so a later re-import can tell which
    # existing tools came from the same spec, to compute the "removed"
    # set without deleting any row (see app/services/tools/openapi_import.py).
    source_url: Mapped[str | None] = mapped_column(Text)
