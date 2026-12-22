"""The real EmbeddingProvider: BAAI/bge-m3 via sentence-transformers,
run locally on CPU inside the worker (Phase 1 fixed choice -- 1024-dim,
multilingual for English/Hindi/Gujarati). See docs/DECISIONS.md P1-001:
this cannot actually download its weights in this sandbox
(huggingface.co isn't reachable), but the class itself is exactly what a
reachable environment would run, unmodified.
"""

import asyncio

from app.services.retrieval.providers import EMBEDDING_DIMENSION, EmbeddingProvider
from sentence_transformers import SentenceTransformer

MODEL_NAME = "BAAI/bge-m3"


class Bgem3EmbeddingProvider(EmbeddingProvider):
    dimension = EMBEDDING_DIMENSION

    def __init__(self, model_name: str = MODEL_NAME, device: str = "cpu") -> None:
        # Loaded once, at construction time (worker/worker/ml/registry.py
        # keeps one process-wide instance so this only happens once per
        # worker process, not once per task).
        self._model = SentenceTransformer(model_name, device=device)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._embed_sync, texts)

    def _embed_sync(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(
            texts,
            normalize_embeddings=True,
            batch_size=16,
            show_progress_bar=False,
        )
        return [vector.tolist() for vector in vectors]
