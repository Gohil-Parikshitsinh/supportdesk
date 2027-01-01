"""Phase 0 contained no real task implementations. Phase 1 adds the real
`ingest_document` task (parses, chunks, embeds, and inserts chunks for a
document -- see worker/worker/ingestion/pipeline.py) and two small
query-time RPC tasks, `embed_texts`/`rerank_pairs`, that the API process
calls synchronously so it never has to import sentence-transformers/
torch itself (see docs/DECISIONS.md P1-002). `ping` is unchanged from
Phase 0.
"""

import asyncio
import uuid
from typing import Any

from app.core.config import get_settings
from app.db.session import get_session_factory, set_tenant_context
from app.models.document import Document, DocumentStatus
from app.services.documents.storage import LocalDiskStorage
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from worker.celery_app import celery_app
from worker.ingestion.pipeline import TransientIngestionError, run_ingestion
from worker.ml.registry import get_embedding_provider, get_reranker
from worker.tenant_context import with_tenant_context


@celery_app.task(name="supportdesk.ping")  # type: ignore[untyped-decorator]  # celery has no stubs
@with_tenant_context
async def ping(session: AsyncSession, *, tenant_id: str) -> dict[str, Any]:
    result = await session.execute(text("SELECT count(*) FROM conversations"))
    count: int = result.scalar_one()
    return {"tenant_id": str(tenant_id), "conversation_count": count}


@with_tenant_context
async def _ingest_document_body(
    session: AsyncSession,
    *,
    tenant_id: str,
    document_id: str,
    storage_path: str,
    mime_type: str,
) -> None:
    await run_ingestion(
        session,
        tenant_id=uuid.UUID(tenant_id),
        document_id=uuid.UUID(document_id),
        storage_path=storage_path,
        mime_type=mime_type,
        storage=LocalDiskStorage(get_settings().storage_dir),
        embedding_provider=get_embedding_provider(),
    )


async def _mark_document_failed(tenant_id: str, document_id: str, error: str) -> None:
    """Runs in a fresh session/transaction, outside whatever transaction
    the failed ingestion attempt rolled back -- used only once retries
    for a transient error are exhausted (the permanent-failure path
    inside run_ingestion already marks the document failed itself, in
    its own transaction, without needing this)."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, uuid.UUID(tenant_id))
        document = await session.get(Document, uuid.UUID(document_id))
        if document is not None:
            document.status = DocumentStatus.failed
            document.error = error[:2000]
        await session.commit()


@celery_app.task(  # type: ignore[untyped-decorator]
    name="supportdesk.ingest_document",
    bind=True,
    max_retries=3,
)
def ingest_document(
    self: Any, *, tenant_id: str, document_id: str, storage_path: str, mime_type: str
) -> None:
    try:
        _ingest_document_body(
            tenant_id=tenant_id,
            document_id=document_id,
            storage_path=storage_path,
            mime_type=mime_type,
        )
    except TransientIngestionError as exc:
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=min(2**self.request.retries, 30)) from exc
        asyncio.run(_mark_document_failed(tenant_id, document_id, str(exc)))
        raise


@celery_app.task(name="supportdesk.embed_texts")  # type: ignore[untyped-decorator]
def embed_texts(texts: list[str]) -> list[list[float]]:
    return asyncio.run(get_embedding_provider().embed(texts))


@celery_app.task(name="supportdesk.rerank_pairs")  # type: ignore[untyped-decorator]
def rerank_pairs(query: str, candidates: list[str]) -> list[float]:
    return asyncio.run(get_reranker().rerank(query, candidates))
