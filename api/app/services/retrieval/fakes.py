"""Deterministic, dependency-free fakes for EmbeddingProvider/Reranker.

Used by every test (api/tests/, and by worker's own tests via the
supportdesk-api workspace dependency) and selected for CI/this sandbox's
`/v1/retrieval/search` via Settings.retrieval_fake_providers (see
docs/DECISIONS.md P1-001/P1-002) -- never downloads a model, never calls
the network, same output every run.

FakeEmbeddingProvider uses the hashing trick (feature hashing): each
whitespace token is hashed into one of 1024 buckets with a deterministic
sign, so texts that share more words end up with higher cosine
similarity -- enough signal for ranking tests to behave like a real
embedding model would, without being one.

FakeReranker scores by token overlap between the query and each
candidate -- a simple, deterministic stand-in for a cross-encoder's
relevance judgement.
"""

import hashlib
import math
import re

from app.services.retrieval.providers import EMBEDDING_DIMENSION, EmbeddingProvider, Reranker

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


class FakeEmbeddingProvider(EmbeddingProvider):
    dimension = EMBEDDING_DIMENSION

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for token in _tokenize(text):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


class FakeReranker(Reranker):
    async def rerank(self, query: str, candidates: list[str]) -> list[float]:
        query_tokens = set(_tokenize(query))
        scores = []
        for candidate in candidates:
            candidate_tokens = set(_tokenize(candidate))
            if not query_tokens or not candidate_tokens:
                scores.append(0.0)
                continue
            overlap = len(query_tokens & candidate_tokens)
            scores.append(overlap / math.sqrt(len(query_tokens) * len(candidate_tokens)))
        return scores
