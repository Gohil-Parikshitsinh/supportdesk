"""Shared test helpers for Phase 1 retrieval/ingestion tests: inserting a
Document/Chunk row directly under a tenant-scoped session, exactly like
test_rls_raw_sql.py/test_tenant_isolation.py do for Phase 0's tables.
Not a test module itself (no test_* functions) -- just a plain import.
"""

import uuid

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.session import set_tenant_context
from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus
from app.services.retrieval.fakes import FakeEmbeddingProvider

_embedder = FakeEmbeddingProvider()


async def insert_document(
    session_factory: async_sessionmaker,
    *,
    tenant_id: uuid.UUID,
    filename: str = "doc.pdf",
    mime_type: str = "application/pdf",
    status: DocumentStatus = DocumentStatus.ready,
) -> uuid.UUID:
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        document = Document(
            tenant_id=tenant_id,
            filename=filename,
            mime_type=mime_type,
            storage_path=f"{tenant_id}/{filename}",
            status=status,
        )
        session.add(document)
        await session.flush()
        await session.commit()
        return document.id


async def insert_chunk(
    session_factory: async_sessionmaker,
    *,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    content: str,
    section: str | None = None,
    page: int | None = None,
) -> uuid.UUID:
    [embedding] = await _embedder.embed([content])
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        chunk = Chunk(
            tenant_id=tenant_id,
            document_id=document_id,
            content=content,
            section=section,
            page=page,
            embedding=embedding,
        )
        session.add(chunk)
        await session.flush()
        await session.commit()
        return chunk.id
