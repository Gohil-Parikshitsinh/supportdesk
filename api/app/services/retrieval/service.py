"""The retrieval service: `search(tenant_id, query, ...)` is what both
`POST /v1/retrieval/search` (the debug/search-playground endpoint) and
the future Phase 4 agent call. Runs lexical and vector retrieval
concurrently (top 20 each, on their own tenant-scoped session so they're
genuinely concurrent -- see the note on AsyncSession below), fuses them
with Reciprocal Rank Fusion, reranks the fused top `top_k`, and returns
the top `rerank_top_n`.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_session_factory, set_tenant_context
from app.schemas.retrieval import RetrievedChunk
from app.services.retrieval.fusion import FusedHit, reciprocal_rank_fusion
from app.services.retrieval.lexical import RetrievalHit, lexical_search
from app.services.retrieval.providers import EmbeddingProvider, Reranker
from app.services.retrieval.vector import vector_search

SessionFactory = Callable[[], AsyncSession] | async_sessionmaker[AsyncSession]


async def _tenant_scoped[T](
    session_factory: SessionFactory,
    tenant_id: uuid.UUID,
    fn: Callable[[AsyncSession], Awaitable[T]],
) -> T:
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        return await fn(session)


async def _filenames_for(
    session_factory: SessionFactory, tenant_id: uuid.UUID, document_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not document_ids:
        return {}

    async def _query(session: AsyncSession) -> dict[uuid.UUID, str]:
        result = await session.execute(
            text("SELECT id, filename FROM documents WHERE id = ANY(:ids)"),
            {"ids": list(document_ids)},
        )
        return {row.id: str(row.filename) for row in result.all()}

    return await _tenant_scoped(session_factory, tenant_id, _query)


async def search(
    tenant_id: uuid.UUID,
    query: str,
    *,
    top_k: int = 8,
    rerank_top_n: int = 4,
    embedding_provider: EmbeddingProvider,
    reranker: Reranker,
    lexical_limit: int = 20,
    vector_limit: int = 20,
    session_factory: SessionFactory | None = None,
) -> list[RetrievedChunk]:
    session_factory = session_factory or get_session_factory()

    if not query.strip():
        return []

    [query_embedding] = await embedding_provider.embed([query])

    async def _lexical(session: AsyncSession) -> list[RetrievalHit]:
        return await lexical_search(session, query, limit=lexical_limit)

    async def _vector(session: AsyncSession) -> list[RetrievalHit]:
        return await vector_search(session, query_embedding, limit=vector_limit)

    lexical_hits, vector_hits = await asyncio.gather(
        _tenant_scoped(session_factory, tenant_id, _lexical),
        _tenant_scoped(session_factory, tenant_id, _vector),
    )

    fused: list[FusedHit] = reciprocal_rank_fusion(lexical_hits, vector_hits)[:top_k]
    if not fused:
        return []

    rerank_scores = await reranker.rerank(query, [hit.content for hit in fused])
    for hit, score in zip(fused, rerank_scores, strict=True):
        hit.rerank_score = score
    fused.sort(key=lambda hit: hit.rerank_score or 0.0, reverse=True)
    top = fused[:rerank_top_n]

    filenames = await _filenames_for(
        session_factory, tenant_id, {hit.document_id for hit in top}
    )

    return [
        RetrievedChunk(
            chunk_id=hit.chunk_id,
            document_id=hit.document_id,
            filename=filenames.get(hit.document_id, "unknown"),
            section=hit.section,
            page=hit.page,
            content=hit.content,
            lexical_rank=hit.lexical_rank,
            vector_rank=hit.vector_rank,
            rrf_score=hit.rrf_score,
            rerank_score=hit.rerank_score or 0.0,
        )
        for hit in top
    ]
