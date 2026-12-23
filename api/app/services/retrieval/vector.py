"""Vector retrieval: pgvector HNSW index (`ix_chunks_embedding_hnsw`,
`vector_cosine_ops` -- api/app/models/chunk.py), ranked by cosine
distance (`<=>`, smaller is closer). Runs under the caller's
tenant-scoped session; RLS does the filtering.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.retrieval.lexical import RetrievalHit

_VECTOR_SQL = text(
    """
    SELECT
        c.id AS chunk_id,
        c.document_id AS document_id,
        c.content AS content,
        c.section AS section,
        c.page AS page,
        (c.embedding <=> CAST(:query_embedding AS vector)) AS distance
    FROM chunks AS c
    WHERE c.embedding IS NOT NULL
    ORDER BY c.embedding <=> CAST(:query_embedding AS vector)
    LIMIT :limit
    """
)


def _to_pgvector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in embedding) + "]"


async def vector_search(
    session: AsyncSession, query_embedding: list[float], *, limit: int = 20
) -> list[RetrievalHit]:
    result = await session.execute(
        _VECTOR_SQL,
        {"query_embedding": _to_pgvector_literal(query_embedding), "limit": limit},
    )
    hits = []
    for row in result.all():
        distance = float(row.distance)
        # Cosine distance is in [0, 2]; turn it into a "higher is better"
        # score so RetrievalHit.score has the same meaning (higher =
        # more relevant) regardless of which retrieval path produced it.
        hits.append(
            RetrievalHit(
                chunk_id=row.chunk_id,
                document_id=row.document_id,
                content=row.content,
                section=row.section,
                page=row.page,
                score=1.0 - distance,
            )
        )
    return hits
