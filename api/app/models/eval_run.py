from typing import Any

from sqlalchemy import Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class EvalRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Phase 6: a published eval run (see eval/agent/README.md). Platform
    -level, not tenant-owned -- one run covers every tenant's cases at
    once, so there is no single tenant to scope it to (same precedent as
    `Tenant` itself having no `tenant_id`/RLS)."""

    __tablename__ = "eval_runs"

    run_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
