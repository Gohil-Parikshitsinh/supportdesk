"""Provider interfaces for embeddings and reranking (Phase 1 fixed choice:
BAAI/bge-m3 for embeddings, BAAI/bge-reranker-v2-m3 for reranking -- see
docs/DECISIONS.md P1-001). Every caller (ingestion, retrieval search)
depends only on these ABCs, never on a concrete implementation, so a
different provider (another local model, an API-based embedding service,
...) can be swapped in by config without touching calling code.

Concrete implementations:
- api/app/services/retrieval/fakes.py: deterministic, dependency-free
  fakes used by every test and by CI (never downloads a model).
- worker/worker/ml/: the real sentence-transformers-backed
  implementations, used directly by the ingestion task. Heavy ML
  libraries are deliberately never imported from the api package --
  see docs/DECISIONS.md P1-002.
- api/app/services/retrieval/remote.py: Celery-RPC clients the API
  process uses at query time to reach the worker's real models without
  importing them itself.
"""

from abc import ABC, abstractmethod

EMBEDDING_DIMENSION = 1024


class EmbeddingProvider(ABC):
    """Embeds a batch of texts into fixed-size vectors.

    `dimension` must be EMBEDDING_DIMENSION (1024) for every
    implementation -- it is the contract `chunks.embedding vector(1024)`
    is built on (see api/app/models/chunk.py).
    """

    dimension: int = EMBEDDING_DIMENSION

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Returns one embedding vector per input text, same order."""
        raise NotImplementedError


class Reranker(ABC):
    """Scores a query against a list of candidate texts.

    Higher score = more relevant. Scores are not assumed to be bounded or
    comparable across calls -- only their relative order within one call
    matters.
    """

    @abstractmethod
    async def rerank(self, query: str, candidates: list[str]) -> list[float]:
        """Returns one score per candidate, same order as `candidates`."""
        raise NotImplementedError
