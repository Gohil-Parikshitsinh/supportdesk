"""POST/GET/DELETE /v1/documents: upload validation, audit log, tenant
isolation and re-upload-replaces-in-place behavior. Ingestion itself
(parsing/chunking/embedding) is exercised directly against
worker.ingestion.pipeline in test_ingestion_pipeline.py -- these tests
only cover the HTTP/DB layer and use a short-lived LocalDiskStorage
against a tmp_path so no Celery worker/broker round trip is needed (the
enqueue call fires-and-forgets a task that nothing consumes in this test
process, which is fine: these tests assert on the Document row the API
itself writes, not on ingestion's result).
"""

import uuid

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import get_session_factory, set_tenant_context
from app.models.audit_log import AuditLog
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


@pytest.fixture(autouse=True)
def _storage_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))


async def test_upload_returns_202_uploaded_and_writes_audit_log(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    resp = await client.post(
        "/v1/documents",
        headers=_admin_headers(tenant),
        files={"file": ("refund-policy.txt", b"1. Refunds\nWe offer refunds.\n", "text/plain")},
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["filename"] == "refund-policy.txt"
    assert body["status"] == "uploaded"

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, uuid.UUID(tenant["tenant_id"]))
        result = await session.execute(
            select(AuditLog).where(AuditLog.action == "document.uploaded")
        )
        rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].target == body["id"]


async def test_widget_key_cannot_upload(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    widget_key = await _issue_widget_key(client, tenant)
    resp = await client.post(
        "/v1/documents",
        headers={"Authorization": f"Bearer {widget_key}"},
        files={"file": ("a.txt", b"hello", "text/plain")},
    )
    assert resp.status_code == 403


async def test_unsupported_extension_is_rejected(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    resp = await client.post(
        "/v1/documents",
        headers=_admin_headers(tenant),
        files={"file": ("virus.exe", b"MZ\x00\x00", "application/octet-stream")},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


async def test_oversized_file_is_rejected(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    too_big = b"x" * (20 * 1024 * 1024 + 1)
    resp = await client.post(
        "/v1/documents",
        headers=_admin_headers(tenant),
        files={"file": ("big.txt", too_big, "text/plain")},
    )
    assert resp.status_code == 413


async def test_list_get_delete_document(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    headers = _admin_headers(tenant)
    upload = await client.post(
        "/v1/documents",
        headers=headers,
        files={"file": ("terms.md", b"# Terms\nBody text.\n", "text/markdown")},
    )
    document_id = upload.json()["id"]

    listed = await client.get("/v1/documents", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == document_id

    got = await client.get(f"/v1/documents/{document_id}", headers=headers)
    assert got.status_code == 200
    assert got.json()["filename"] == "terms.md"

    deleted = await client.delete(f"/v1/documents/{document_id}", headers=headers)
    assert deleted.status_code == 204

    missing = await client.get(f"/v1/documents/{document_id}", headers=headers)
    assert missing.status_code == 404


async def test_reuploading_same_filename_replaces_in_place(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    headers = _admin_headers(tenant)
    first = await client.post(
        "/v1/documents",
        headers=headers,
        files={"file": ("policy.txt", b"v1", "text/plain")},
    )
    second = await client.post(
        "/v1/documents",
        headers=headers,
        files={"file": ("policy.txt", b"v2", "text/plain")},
    )
    assert first.json()["id"] == second.json()["id"]

    listed = await client.get("/v1/documents", headers=headers)
    assert listed.json()["total"] == 1


async def test_get_chunk_returns_real_content(client: httpx.AsyncClient, tenant_factory) -> None:
    """Codex finding #12: the only way to get a chunk's real content over
    the public API -- `eval/agent/runner.py`'s groundedness judge uses
    this (via its own `chunk_id` + admin key) instead of just the
    citation label."""
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    document_id = await insert_document(
        session_factory, tenant_id=tenant_id, filename="refund-policy.pdf"
    )
    chunk_id = await insert_chunk(
        session_factory,
        tenant_id=tenant_id,
        document_id=document_id,
        content="Refunds must be requested within 7 days of delivery.",
        section="2.1",
        page=1,
    )

    resp = await client.get(f"/v1/documents/chunks/{chunk_id}", headers=_admin_headers(tenant))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["content"] == "Refunds must be requested within 7 days of delivery."
    assert body["document_id"] == str(document_id)
    assert body["section"] == "2.1"
    assert body["page"] == 1


async def test_widget_key_cannot_read_a_chunk(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    document_id = await insert_document(session_factory, tenant_id=tenant_id)
    chunk_id = await insert_chunk(
        session_factory, tenant_id=tenant_id, document_id=document_id, content="secret policy text"
    )
    widget_key = await _issue_widget_key(client, tenant)

    resp = await client.get(
        f"/v1/documents/chunks/{chunk_id}", headers={"Authorization": f"Bearer {widget_key}"}
    )

    assert resp.status_code == 403


async def test_tenant_a_cannot_read_tenant_b_chunk(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    session_factory = get_session_factory()
    tenant_b_id = uuid.UUID(tenant_b["tenant_id"])
    document_id = await insert_document(session_factory, tenant_id=tenant_b_id)
    chunk_id = await insert_chunk(
        session_factory,
        tenant_id=tenant_b_id,
        document_id=document_id,
        content="tenant b's own text",
    )

    resp = await client.get(f"/v1/documents/chunks/{chunk_id}", headers=_admin_headers(tenant_a))

    assert resp.status_code == 404


async def test_tenant_a_cannot_see_or_delete_tenant_b_document(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()

    upload = await client.post(
        "/v1/documents",
        headers=_admin_headers(tenant_b),
        files={"file": ("b-only.txt", b"secret", "text/plain")},
    )
    document_id = upload.json()["id"]

    got = await client.get(f"/v1/documents/{document_id}", headers=_admin_headers(tenant_a))
    assert got.status_code == 404

    listed = await client.get("/v1/documents", headers=_admin_headers(tenant_a))
    assert listed.json()["total"] == 0

    deleted = await client.delete(
        f"/v1/documents/{document_id}", headers=_admin_headers(tenant_a)
    )
    assert deleted.status_code == 404
