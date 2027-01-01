import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus
from app.services.documents.storage import Storage

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB

ALLOWED_EXTENSIONS: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "html": "text/html",
    "htm": "text/html",
    "md": "text/markdown",
    "txt": "text/plain",
}


class UnsupportedFileTypeError(ValueError):
    pass


class FileTooLargeError(ValueError):
    pass


def mime_type_for_filename(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedFileTypeError(
            f"Unsupported file extension: '.{ext}'. Allowed: "
            f"{', '.join(sorted(set(ALLOWED_EXTENSIONS)))}"
        )
    return ALLOWED_EXTENSIONS[ext]


async def _write_audit_log(
    session: AsyncSession, *, tenant_id: uuid.UUID, actor: str, action: str, document: Document
) -> None:
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor=actor,
            action=action,
            target=str(document.id),
            diff={"filename": document.filename, "status": document.status.value},
        )
    )


async def create_document(
    session: AsyncSession,
    storage: Storage,
    *,
    tenant_id: uuid.UUID,
    actor: str,
    filename: str,
    data: bytes,
) -> tuple[Document, bool]:
    """Creates (or, if a document with this filename already exists for
    this tenant, replaces in place -- "re-uploading the same file
    replaces old chunks") a Document row, persists the bytes via
    `storage`, writes an audit_log row, and returns (document, is_replace).
    Does not enqueue ingestion -- see app/services/ingestion/enqueue.py.
    """
    if len(data) > MAX_UPLOAD_BYTES:
        raise FileTooLargeError(f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")
    mime_type = mime_type_for_filename(filename)

    existing = await session.execute(
        select(Document).where(Document.filename == filename)
    )
    document = existing.scalar_one_or_none()
    is_replace = document is not None

    if document is None:
        document = Document(
            tenant_id=tenant_id,
            filename=filename,
            mime_type=mime_type,
            storage_path="",
            status=DocumentStatus.uploaded,
        )
        session.add(document)
    else:
        document.mime_type = mime_type
        document.status = DocumentStatus.uploaded
        document.error = None
    await session.flush()

    storage_path = await storage.save(
        tenant_id=tenant_id, document_id=document.id, filename=filename, data=data
    )
    document.storage_path = storage_path
    await session.flush()
    # `updated_at` is onupdate=func.now() (a server-side function, not a
    # literal the client knows) -- after the UPDATE above it's expired;
    # refresh so the caller's model_validate() never tries to lazy-load
    # it outside of an awaited context (MissingGreenlet).
    await session.refresh(document)

    await _write_audit_log(
        session,
        tenant_id=tenant_id,
        actor=actor,
        action="document.replaced" if is_replace else "document.uploaded",
        document=document,
    )
    return document, is_replace


async def list_documents(
    session: AsyncSession, *, limit: int, offset: int
) -> tuple[list[Document], int]:
    total = (await session.execute(select(func.count()).select_from(Document))).scalar_one()
    result = await session.execute(
        select(Document).order_by(Document.created_at.desc()).limit(limit).offset(offset)
    )
    return list(result.scalars().all()), total


async def get_document(session: AsyncSession, document_id: uuid.UUID) -> Document | None:
    result = await session.execute(select(Document).where(Document.id == document_id))
    return result.scalar_one_or_none()


async def get_chunk(session: AsyncSession, chunk_id: uuid.UUID) -> Chunk | None:
    """W4B-003 (Codex finding #12): a tenant-scoped (RLS, same as every
    other read in this module -- no explicit `tenant_id` filter needed)
    lookup of one chunk's real content by id, so a caller that only has a
    citation's `chunk_id` (e.g. `eval/agent/runner.py`'s groundedness
    judge, see docs/DECISIONS.md W4B-003) can fetch what the chunk
    actually says, not just its citation label."""
    result = await session.execute(select(Chunk).where(Chunk.id == chunk_id))
    return result.scalar_one_or_none()


async def delete_document(
    session: AsyncSession, storage: Storage, *, document: Document, actor: str
) -> None:
    """Deletes the document row (chunks cascade via the FK's
    ON DELETE CASCADE -- see api/app/models/chunk.py) and the stored
    file, and writes an audit_log row. Order: delete the DB row first (so
    a crash between the two steps leaves an orphaned file, not an
    orphaned DB reference that 404s on read)."""
    await _write_audit_log(
        session,
        tenant_id=document.tenant_id,
        actor=actor,
        action="document.deleted",
        document=document,
    )
    storage_path = document.storage_path
    await session.delete(document)
    await session.flush()
    if storage_path:
        await storage.delete(storage_path)
