"""Lexical-only, vector-only and hybrid retrieval paths (Phase 1's DoD
item), plus tenant isolation for search, all against a real Postgres
with chunks inserted directly (see tests/retrieval_helpers.py) and
FakeEmbeddingProvider/FakeReranker (never a real model)."""

import uuid

from app.db.session import get_session_factory, set_tenant_context
from app.services.retrieval.fakes import FakeEmbeddingProvider, FakeReranker
from app.services.retrieval.lexical import lexical_search
from app.services.retrieval.service import search
from app.services.retrieval.vector import vector_search
from tests.retrieval_helpers import insert_chunk, insert_document


async def _seed_refund_and_shipping(tenant_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    session_factory = get_session_factory()
    document_id = await insert_document(session_factory, tenant_id=tenant_id, filename="policy.pdf")
    refund_chunk_id = await insert_chunk(
        session_factory,
        tenant_id=tenant_id,
        document_id=document_id,
        content="A refund is available within thirty days of purchase for unused items.",
        section="3. Refunds",
        page=2,
    )
    shipping_chunk_id = await insert_chunk(
        session_factory,
        tenant_id=tenant_id,
        document_id=document_id,
        content="Standard shipping takes five to seven business days nationwide.",
        section="4. Shipping",
        page=3,
    )
    return refund_chunk_id, shipping_chunk_id


async def test_lexical_search_ranks_matching_chunk_first(tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    refund_chunk_id, shipping_chunk_id = await _seed_refund_and_shipping(tenant_id)

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        hits = await lexical_search(session, "refund thirty days", limit=20)

    assert hits, "lexical search returned nothing"
    assert hits[0].chunk_id == refund_chunk_id
    assert shipping_chunk_id not in {h.chunk_id for h in hits} or hits[0].score > 0


async def test_vector_search_ranks_semantically_closer_chunk_first(tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    refund_chunk_id, shipping_chunk_id = await _seed_refund_and_shipping(tenant_id)

    embedder = FakeEmbeddingProvider()
    [query_embedding] = await embedder.embed(["refund policy for unused purchases"])

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        hits = await vector_search(session, query_embedding, limit=20)

    assert hits
    assert hits[0].chunk_id == refund_chunk_id
    assert hits[0].score >= next(
        (h.score for h in hits if h.chunk_id == shipping_chunk_id), -1.0
    )


async def test_hybrid_search_fuses_and_reranks(tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    refund_chunk_id, _shipping_chunk_id = await _seed_refund_and_shipping(tenant_id)

    results = await search(
        tenant_id,
        "What is the refund policy?",
        top_k=8,
        rerank_top_n=4,
        embedding_provider=FakeEmbeddingProvider(),
        reranker=FakeReranker(),
        session_factory=get_session_factory(),
    )

    assert results
    top = results[0]
    assert top.chunk_id == refund_chunk_id
    assert top.filename == "policy.pdf"
    assert top.section == "3. Refunds"
    assert top.page == 2
    assert top.rrf_score > 0
    assert top.rerank_score >= 0
    assert top.lexical_rank is not None or top.vector_rank is not None


async def test_empty_query_returns_no_results(tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    await _seed_refund_and_shipping(tenant_id)

    results = await search(
        tenant_id,
        "   ",
        embedding_provider=FakeEmbeddingProvider(),
        reranker=FakeReranker(),
        session_factory=get_session_factory(),
    )
    assert results == []


async def test_tenant_a_search_finds_nothing_in_tenant_b_documents(tenant_factory) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    tenant_a_id = uuid.UUID(tenant_a["tenant_id"])
    tenant_b_id = uuid.UUID(tenant_b["tenant_id"])

    session_factory = get_session_factory()
    document_id = await insert_document(
        session_factory, tenant_id=tenant_b_id, filename="b-only-policy.pdf"
    )
    await insert_chunk(
        session_factory,
        tenant_id=tenant_b_id,
        document_id=document_id,
        content="This unique quetzalcoatl refund clause only exists for tenant B.",
        section="9. Secret",
        page=1,
    )

    results = await search(
        tenant_a_id,
        "quetzalcoatl refund clause",
        embedding_provider=FakeEmbeddingProvider(),
        reranker=FakeReranker(),
        session_factory=session_factory,
    )
    assert results == []

    async with session_factory() as session:
        await set_tenant_context(session, tenant_a_id)
        lexical_hits = await lexical_search(session, "quetzalcoatl refund clause")
    assert lexical_hits == []
