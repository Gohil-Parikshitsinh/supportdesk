"""Picks the concrete EmbeddingProvider/Reranker pair for the
`/v1/retrieval/search` debug endpoint, based on Settings.retrieval_fake_providers
(see docs/DECISIONS.md P1-001/P1-002). Used only as a FastAPI dependency
default; tests construct FakeEmbeddingProvider/FakeReranker directly and
never go through this factory, so its branch choice never affects what a
test actually exercises.
"""

from functools import lru_cache

from app.core.config import get_settings
from app.services.retrieval.fakes import FakeEmbeddingProvider, FakeReranker
from app.services.retrieval.providers import EmbeddingProvider, Reranker
from app.services.retrieval.remote import WorkerEmbeddingProvider, WorkerReranker


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    if get_settings().retrieval_fake_providers:
        return FakeEmbeddingProvider()
    return WorkerEmbeddingProvider()


@lru_cache
def get_reranker() -> Reranker:
    if get_settings().retrieval_fake_providers:
        return FakeReranker()
    return WorkerReranker()
