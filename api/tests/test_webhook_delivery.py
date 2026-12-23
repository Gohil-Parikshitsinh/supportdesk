"""End-to-end webhook delivery: signs, posts to a real mock tenant API,
and that API verifies the signature.

Calls `_deliver_once` (the plain async delivery logic, exported
separately from the Celery-task-wrapped `deliver_webhook` specifically so
it can be driven directly against an already tenant-scoped session -- see
worker/worker/webhook_tasks.py) rather than the task itself: the task
wrapper's `with_tenant_context` calls `asyncio.run()`, which cannot nest
inside the event loop these `async def test_...` functions already run
on, and the API and worker are separate OS processes in real deployment,
each with their own independent DB engine/connection-pool singleton --
driving the Celery task object directly from inside this same test
process would make them (unrealistically) share one.
"""

import uuid

import httpx
from worker.webhook_tasks import _deliver_once

from app.db.session import get_session_factory, set_tenant_context


async def _register_secret_with_mock(port: int, token: str, secret: str) -> None:
    async with httpx.AsyncClient() as c:
        resp = await c.post(
            f"http://localhost:{port}/admin/webhook-secret",
            headers={"Authorization": f"Bearer {token}"},
            json={"secret": secret},
        )
        resp.raise_for_status()


async def _run_delivery(tenant_id: str, delivery: dict, endpoint_id: str, attempt: int) -> dict:
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, uuid.UUID(tenant_id))
        result = await _deliver_once(
            session,
            tenant_id=tenant_id,
            delivery_id=delivery["id"],
            endpoint_id=endpoint_id,
            event=delivery["event"],
            payload=delivery["payload"],
            attempt=attempt,
        )
        await session.commit()
        return result


async def test_webhook_delivers_and_mock_api_verifies_signature(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = int(mock_tenant_apis["kapda-co"]["port"])
    token = str(mock_tenant_apis["kapda-co"]["token"])

    create_resp = await client.post(
        "/v1/webhooks",
        json={
            "url": f"http://localhost:{port}/webhooks/supportdesk",
            "events": ["*"],
            "enabled": True,
        },
        headers=headers,
    )
    assert create_resp.status_code == 201
    secret = create_resp.json()["secret"]
    endpoint_id = create_resp.json()["id"]
    await _register_secret_with_mock(port, token, secret)

    test_resp = await client.post(f"/v1/webhooks/{endpoint_id}/test", headers=headers)
    assert test_resp.status_code == 202
    delivery = test_resp.json()

    result = await _run_delivery(tenant["tenant_id"], delivery, endpoint_id, attempt=1)
    assert result["status"] == "delivered"

    deliveries = await client.get(f"/v1/webhooks/{endpoint_id}/deliveries", headers=headers)
    row = deliveries.json()[0]
    assert row["status"] == "delivered"
    assert row["attempts"] == 1
    assert row["last_error"] is None

    received = httpx.get(f"http://localhost:{port}/webhooks/received", timeout=5.0).json()
    assert any(e["event"] == "ping" for e in received)


async def test_webhook_signature_is_rejected_with_wrong_secret(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = int(mock_tenant_apis["carefirst-clinic"]["port"])
    token = str(mock_tenant_apis["carefirst-clinic"]["token"])

    create_resp = await client.post(
        "/v1/webhooks",
        json={
            "url": f"http://localhost:{port}/webhooks/supportdesk",
            "events": ["*"],
            "enabled": True,
        },
        headers=headers,
    )
    endpoint_id = create_resp.json()["id"]
    # Register a DIFFERENT secret with the mock API than the one SupportDesk
    # will actually sign with -- simulates a misconfigured/compromised
    # delivery and proves the mock API's verification actually matters.
    await _register_secret_with_mock(port, token, "not-the-real-secret")

    test_resp = await client.post(f"/v1/webhooks/{endpoint_id}/test", headers=headers)
    delivery = test_resp.json()

    result = await _run_delivery(tenant["tenant_id"], delivery, endpoint_id, attempt=1)
    assert result["status"] == "retry_scheduled"
    assert result["countdown"] == 60

    deliveries = await client.get(f"/v1/webhooks/{endpoint_id}/deliveries", headers=headers)
    row = deliveries.json()[0]
    assert row["status"] == "pending"
    assert row["attempts"] == 1
    assert "401" in (row["last_error"] or "")


async def test_webhook_delivery_fails_after_max_attempts(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    # A port nothing listens on -- every attempt fails with a connection error.
    create_resp = await client.post(
        "/v1/webhooks",
        json={"url": "http://localhost:19999/nowhere", "events": ["*"], "enabled": True},
        headers=headers,
    )
    endpoint_id = create_resp.json()["id"]

    test_resp = await client.post(f"/v1/webhooks/{endpoint_id}/test", headers=headers)
    delivery = test_resp.json()

    result = await _run_delivery(
        tenant["tenant_id"], delivery, endpoint_id, attempt=6  # simulate the final attempt
    )
    assert result["status"] == "failed"

    deliveries = await client.get(f"/v1/webhooks/{endpoint_id}/deliveries", headers=headers)
    row = deliveries.json()[0]
    assert row["status"] == "failed"
    assert row["attempts"] == 6
    assert row["last_error"]
