"""Lexical retrieval: PostgreSQL full-text search over `chunks.tsv`
(generated with the `'simple'` text search config -- see
docs/DECISIONS.md P1-003 for why, versus the `'english'` config Phase 0
originally used) ranked with `ts_rank_cd` (a BM25-style, but not
BM25-identical, ranking function -- see P1-003 for the difference).

Runs under the caller's tenant-scoped session (RLS does the filtering;
this file never adds its own `WHERE tenant_id = ...`).
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_LEXICAL_SQL = text(
    """
    SELECT
        c.id AS chunk_id,
        c.document_id AS document_id,
        c.content AS content,
        c.section AS section,
        c.page AS page,
        ts_rank_cd(c.tsv, websearch_to_tsquery('simple', :query)) AS score
    FROM chunks AS c
    WHERE c.tsv @@ websearch_to_tsquery('simple', :query)
    ORDER BY score DESC
    LIMIT :limit
    """
)


@dataclass(frozen=True)
class RetrievalHit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    content: str
    section: str | None
    page: int | None
    score: float


async def lexical_search(
    session: AsyncSession, query: str, *, limit: int = 20
) -> list[RetrievalHit]:
    if not query.strip():
        return []
    result = await session.execute(_LEXICAL_SQL, {"query": query, "limit": limit})
    return [
        RetrievalHit(
            chunk_id=row.chunk_id,
            document_id=row.document_id,
            content=row.content,
            section=row.section,
            page=row.page,
            score=float(row.score),
        )
        for row in result.all()
    ]
