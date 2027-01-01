"""Reciprocal Rank Fusion (k=60, per Phase 1's fixed choice): merges the
lexical and vector hit lists (each already ranked, best first) into one
ranked list, by rank position alone -- the two lists' raw scores are
never on comparable scales (ts_rank_cd vs. cosine similarity), which is
exactly the problem RRF sidesteps.
"""

import uuid
from dataclasses import dataclass

from app.services.retrieval.lexical import RetrievalHit

RRF_K = 60


@dataclass
class FusedHit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    content: str
    section: str | None
    page: int | None
    lexical_rank: int | None
    vector_rank: int | None
    rrf_score: float
    rerank_score: float | None = None


def reciprocal_rank_fusion(
    lexical_hits: list[RetrievalHit],
    vector_hits: list[RetrievalHit],
    *,
    k: int = RRF_K,
) -> list[FusedHit]:
    fused: dict[uuid.UUID, FusedHit] = {}

    def _get_or_create(hit: RetrievalHit) -> FusedHit:
        existing = fused.get(hit.chunk_id)
        if existing is not None:
            return existing
        created = FusedHit(
            chunk_id=hit.chunk_id,
            document_id=hit.document_id,
            content=hit.content,
            section=hit.section,
            page=hit.page,
            lexical_rank=None,
            vector_rank=None,
            rrf_score=0.0,
        )
        fused[hit.chunk_id] = created
        return created

    for rank, hit in enumerate(lexical_hits, start=1):
        entry = _get_or_create(hit)
        entry.lexical_rank = rank
        entry.rrf_score += 1.0 / (k + rank)

    for rank, hit in enumerate(vector_hits, start=1):
        entry = _get_or_create(hit)
        entry.vector_rank = rank
        entry.rrf_score += 1.0 / (k + rank)

    return sorted(fused.values(), key=lambda e: e.rrf_score, reverse=True)
