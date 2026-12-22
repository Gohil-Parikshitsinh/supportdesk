"""Process-wide singleton real model instances: both the ingestion task
and the query-time `supportdesk.embed_texts`/`supportdesk.rerank_pairs`
tasks (worker/worker/tasks.py) use these, so a model loads at most once
per worker process -- not once per task invocation. See
docs/DECISIONS.md P1-002.
"""

from functools import lru_cache

from worker.ml.embedding import Bgem3EmbeddingProvider
from worker.ml.reranker import BgeRerankerV2M3


@lru_cache
def get_embedding_provider() -> Bgem3EmbeddingProvider:
    return Bgem3EmbeddingProvider()


@lru_cache
def get_reranker() -> BgeRerankerV2M3:
    return BgeRerankerV2M3()
