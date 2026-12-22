import uuid

from pydantic import BaseModel, Field


class RetrievedChunk(BaseModel):
    """One hybrid-search result. This is what
    `app.services.retrieval.service.search()` returns, and what the
    Phase 4 agent will consume directly (in-process, not over HTTP) --
    the `/v1/retrieval/search` endpoint below is a thin wrapper that adds
    the citation label for the UI's search playground.
    """

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    section: str | None
    page: int | None
    content: str
    lexical_rank: int | None
    vector_rank: int | None
    rrf_score: float
    rerank_score: float


class CitationOut(BaseModel):
    """Matches the `citations jsonb` shape in `messages` -- see
    docs/CONTRACTS.md "Phase 1: citation shape"."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    label: str


class RetrievedChunkOut(RetrievedChunk):
    citation: CitationOut


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=8, ge=1, le=50)
    rerank_top_n: int = Field(default=4, ge=1, le=20)


class SearchResponse(BaseModel):
    query: str
    results: list[RetrievedChunkOut]
