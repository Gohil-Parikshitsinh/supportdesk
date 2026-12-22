"""`run_ingestion`: the actual ingestion pipeline body, independent of
Celery -- the `ingest_document` task (worker/worker/tasks.py) is a thin
wrapper around this that supplies the real Storage/EmbeddingProvider and
handles retries; tests call this function directly with
FakeEmbeddingProvider injected (never downloading a model, never going
through a Celery broker) against a real Postgres, per the Phase 1
prompt's testing guardrails.
"""

import uuid

from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus
from app.services.documents.storage import Storage
from app.services.retrieval.providers import EmbeddingProvider
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from worker.ingestion.chunking import chunk_document
from worker.ingestion.parsing import ParsingError, UnsupportedFileTypeError, parse_document

EMBED_BATCH_SIZE = 16


class TransientIngestionError(Exception):
    """A failure worth retrying (storage/DB/embedding-call hiccup, not a
    bad file). The Celery task retries these up to 3 times; see
    worker/worker/tasks.py."""


async def _mark_failed(session: AsyncSession, document: Document, error: str) -> None:
    document.status = DocumentStatus.failed
    document.error = error[:2000]
    await session.flush()


async def run_ingestion(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    storage_path: str,
    mime_type: str,
    storage: Storage,
    embedding_provider: EmbeddingProvider,
    batch_size: int = EMBED_BATCH_SIZE,
) -> None:
    document = await session.get(Document, document_id)
    if document is None:
        # Tenant-scoped session; a None here means either a race with a
        # delete or (under RLS) that this document doesn't belong to
        # tenant_id -- either way, there is nothing to ingest.
        return

    document.status = DocumentStatus.processing
    document.error = None
    await session.flush()

    try:
        data = await storage.read(storage_path)
    except OSError as exc:
        raise TransientIngestionError(f"Could not read stored file: {exc}") from exc

    try:
        paragraphs = parse_document(data, mime_type)
    except (UnsupportedFileTypeError, ParsingError) as exc:
        await _mark_failed(session, document, str(exc))
        return

    chunks = chunk_document(paragraphs)
    if not chunks:
        await _mark_failed(session, document, "No extractable text found in document")
        return

    try:
        embeddings: list[list[float]] = []
        for i in range(0, len(chunks), batch_size):
            batch = [c.content for c in chunks[i : i + batch_size]]
            embeddings.extend(await embedding_provider.embed(batch))
    except Exception as exc:
        raise TransientIngestionError(f"Embedding failed: {exc}") from exc

    # Re-ingestion (retry, or re-uploading the same file under the same
    # document_id -- see api/app/services/documents/service.py) replaces
    # old chunks; done right before inserting the new ones so a failure
    # earlier in this function never touches previously-ready chunks.
    await session.execute(delete(Chunk).where(Chunk.document_id == document_id))

    for chunk, embedding in zip(chunks, embeddings, strict=True):
        session.add(
            Chunk(
                tenant_id=tenant_id,
                document_id=document_id,
                content=chunk.content,
                section=chunk.section,
                page=chunk.page,
                embedding=embedding,
            )
        )

    document.status = DocumentStatus.ready
    document.error = None
    await session.flush()


async def count_chunks(session: AsyncSession, document_id: uuid.UUID) -> int:
    result = await session.execute(select(Chunk).where(Chunk.document_id == document_id))
    return len(result.scalars().all())
