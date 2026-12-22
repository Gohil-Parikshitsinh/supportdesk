"""Process-wide singleton model instances: both the ingestion task
and the query-time `supportdesk.embed_texts`/`supportdesk.rerank_pairs`
tasks (worker/worker/tasks.py) use these, so a model loads at most once
per worker process -- not once per task invocation. See
docs/DECISIONS.md P1-002.

`Settings.retrieval_fake_providers` previously only gated the API's
query-time provider choice (api/app/services/retrieval/factory.py); the
real ingestion task always constructed the real bge-m3/bge-reranker-v2-m3
classes unconditionally, with no override, so a document uploaded in an
environment that cannot reach huggingface.co (this sandbox) could never
reach "ready" -- found during Phase 1/2/3 integration (see
docs/COORDINATION.md). Extended here (P-fix, see docs/DECISIONS.md) so
the same flag also controls the worker's real task, not just the API's.
The worker already depends on the api package (uv workspace: worker ->
api), so importing the fakes from there adds no new dependency.
"""

from functools import lru_cache

from app.core.config import get_settings
from app.services.retrieval.fakes import FakeEmbeddingProvider, FakeReranker
from app.services.retrieval.providers import EmbeddingProvider, Reranker

from worker.ml.embedding import Bgem3EmbeddingProvider
from worker.ml.reranker import BgeRerankerV2M3


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    if get_settings().retrieval_fake_providers:
        return FakeEmbeddingProvider()
    return Bgem3EmbeddingProvider()


@lru_cache
def get_reranker() -> Reranker:
    if get_settings().retrieval_fake_providers:
        return FakeReranker()
    return BgeRerankerV2M3()
