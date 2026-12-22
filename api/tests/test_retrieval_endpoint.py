"""POST /v1/retrieval/search: admin-scope only (widget keys get 403),
returns cited hybrid-search results. Uses the real endpoint wiring
(app/services/retrieval/factory.py), which this sandbox's api/.env
points at the fakes (RETRIEVAL_FAKE_PROVIDERS=true -- see
docs/DECISIONS.md P1-001/P1-002), so this never downloads a model or
talks to Celery."""

import uuid

import httpx

from app.db.session import get_session_factory
from tests.retrieval_helpers import insert_chunk, insert_document


def _admin_headers(tenant: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tenant['admin_key']}"}


async def _issue_widget_key(client: httpx.AsyncClient, tenant: dict) -> str:
    resp = await client.post(
        "/v1/api-keys",
        json={"name": "widget", "admin": False},
        headers=_admin_headers(tenant),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["key"]


async def test_widget_key_gets_403(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    widget_key = await _issue_widget_key(client, tenant)
    resp = await client.post(
        "/v1/retrieval/search",
        headers={"Authorization": f"Bearer {widget_key}"},
        json={"query": "refund"},
    )
    assert resp.status_code == 403


async def test_admin_key_gets_cited_results(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    document_id = await insert_document(
        session_factory, tenant_id=tenant_id, filename="refund-policy.pdf"
    )
    await insert_chunk(
        session_factory,
        tenant_id=tenant_id,
        document_id=document_id,
        content="Refund requests must be submitted within thirty days of purchase.",
        section="3. Refunds > 3.2 International returns",
        page=4,
    )

    resp = await client.post(
        "/v1/retrieval/search",
        headers=_admin_headers(tenant),
        json={"query": "refund within thirty days", "top_k": 8, "rerank_top_n": 4},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["results"], "expected at least one result"
    top = body["results"][0]
    assert top["citation"]["label"] == "Refund Policy §3.2, p.4"
    assert top["citation"]["chunk_id"] == top["chunk_id"]


async def test_bad_top_k_is_rejected(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    resp = await client.post(
        "/v1/retrieval/search",
        headers=_admin_headers(tenant),
        json={"query": "refund", "top_k": 0},
    )
    assert resp.status_code == 422
