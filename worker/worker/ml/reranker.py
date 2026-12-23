"""The real Reranker: BAAI/bge-reranker-v2-m3, a multilingual
cross-encoder, via sentence-transformers' CrossEncoder (Phase 1 fixed
choice). See docs/DECISIONS.md P1-001: cannot actually download its
weights in this sandbox; the class is exactly what a reachable
environment would run, unmodified.
"""

import asyncio

from app.services.retrieval.providers import Reranker
from sentence_transformers import CrossEncoder

MODEL_NAME = "BAAI/bge-reranker-v2-m3"


class BgeRerankerV2M3(Reranker):
    def __init__(self, model_name: str = MODEL_NAME, device: str = "cpu") -> None:
        self._model = CrossEncoder(model_name, device=device, max_length=512)

    async def rerank(self, query: str, candidates: list[str]) -> list[float]:
        return await asyncio.to_thread(self._rerank_sync, query, candidates)

    def _rerank_sync(self, query: str, candidates: list[str]) -> list[float]:
        pairs = [(query, candidate) for candidate in candidates]
        scores = self._model.predict(pairs)
        return [float(score) for score in scores]
