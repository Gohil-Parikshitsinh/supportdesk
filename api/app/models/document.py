import enum

from sqlalchemy import Enum, ForeignKeyConstraint, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class DocumentStatus(str, enum.Enum):
    uploaded = "uploaded"
    processing = "processing"
    ready = "ready"
    failed = "failed"


document_status_enum = Enum(DocumentStatus, name="document_status", native_enum=True)


class Document(TenantOwnedMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_documents_tenant_id"),
    )

    filename: Mapped[str] = mapped_column(nullable=False)
    mime_type: Mapped[str] = mapped_column(nullable=False)
    storage_path: Mapped[str] = mapped_column(nullable=False)
    status: Mapped[DocumentStatus] = mapped_column(
        document_status_enum, nullable=False, server_default=DocumentStatus.uploaded.value
    )
    error: Mapped[str | None] = mapped_column(Text)
