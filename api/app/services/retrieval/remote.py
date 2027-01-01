"""Celery-RPC EmbeddingProvider/Reranker: the API process's "real"
providers at query time, without ever importing sentence-transformers/
torch itself. See docs/DECISIONS.md P1-002.

Each call sends a task to the worker (`supportdesk.embed_texts` /
`supportdesk.rerank_pairs`, defined in worker/worker/tasks.py) and blocks
on the Celery result backend inside a thread (`asyncio.to_thread`) so the
event loop isn't blocked while waiting. The worker holds the actual
models as process-wide singletons (worker/worker/ml/registry.py), so
this round trip pays network/serialization cost but not model-load cost
per call.
"""

import asyncio

from celery import Celery

from app.core.config import get_settings
from app.services.retrieval.providers import EMBEDDING_DIMENSION, EmbeddingProvider, Reranker

EMBED_TASK_NAME = "supportdesk.embed_texts"
RERANK_TASK_NAME = "supportdesk.rerank_pairs"


def _client() -> Celery:
    """A Celery app used only to send tasks and fetch results -- it
    never registers/runs tasks itself, so it stays a lightweight client
    even though `api` doesn't depend on `worker`.
    """
    settings = get_settings()
    return Celery("supportdesk_api_client", broker=settings.redis_url, backend=settings.redis_url)


class WorkerEmbeddingProvider(EmbeddingProvider):
    dimension = EMBEDDING_DIMENSION

    def __init__(self, timeout: float | None = None) -> None:
        self._timeout = timeout or get_settings().retrieval_worker_rpc_timeout_seconds
        self._app = _client()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        async_result = self._app.send_task(EMBED_TASK_NAME, kwargs={"texts": texts})
        result: list[list[float]] = await asyncio.to_thread(async_result.get, timeout=self._timeout)
        return result


class WorkerReranker(Reranker):
    def __init__(self, timeout: float | None = None) -> None:
        self._timeout = timeout or get_settings().retrieval_worker_rpc_timeout_seconds
        self._app = _client()

    async def rerank(self, query: str, candidates: list[str]) -> list[float]:
        async_result = self._app.send_task(
            RERANK_TASK_NAME, kwargs={"query": query, "candidates": candidates}
        )
        result: list[float] = await asyncio.to_thread(async_result.get, timeout=self._timeout)
        return result
