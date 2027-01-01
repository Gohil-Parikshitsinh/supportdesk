"""Definition of Done: tenant A can never see or act on tenant B's
handoffs, usage, or vault entries -- Phase 5 features on top of Phase 0's
RLS foundation. See api/tests/test_tenant_isolation.py (Phase 0),
test_phase2_tenant_isolation.py (Phase 2) and test_phase4_tenant_isolation.py
(Phase 4) for the equivalent coverage of earlier phases.
"""

import uuid

import httpx

from app.contracts.registry import get_handoff_service
from app.guardrails.vault import VaultService


async def _make_conversation_and_handoff(
    client: httpx.AsyncClient, tenant: dict
) -> tuple[uuid.UUID, uuid.UUID]:
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    resp = await client.post(
        "/v1/chat/messages",
        json={"text": "hi", "client_msg_id": "seed-1"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    conversation_id = uuid.UUID(resp.json()["conversation_id"])

    tenant_id = uuid.UUID(tenant["tenant_id"])
    service = get_handoff_service()
    handoff_id = await service.escalate(
        tenant_id, conversation_id, "test reason", 0.3, "test summary"
    )
    return conversation_id, handoff_id


async def test_tenant_b_does_not_see_tenant_as_handoffs_in_the_list(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    await _make_conversation_and_handoff(client, tenant_a)

    resp_b = await client.get(
        "/v1/handoffs", headers={"Authorization": f"Bearer {tenant_b['admin_key']}"}
    )
    assert resp_b.status_code == 200
    assert resp_b.json()["items"] == []

    resp_a = await client.get(
        "/v1/handoffs", headers={"Authorization": f"Bearer {tenant_a['admin_key']}"}
    )
    assert len(resp_a.json()["items"]) == 1


async def test_tenant_b_cannot_claim_tenant_as_handoff(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    _, handoff_id = await _make_conversation_and_handoff(client, tenant_a)

    resp = await client.post(
        f"/v1/handoffs/{handoff_id}/claim",
        json={"agent_name": "mallory"},
        headers={"Authorization": f"Bearer {tenant_b['admin_key']}"},
    )
    # RLS hides the row entirely -- indistinguishable from "doesn't exist".
    assert resp.status_code == 404


async def test_tenant_b_cannot_reply_to_or_resolve_tenant_as_handoff(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    _, handoff_id = await _make_conversation_and_handoff(client, tenant_a)
    headers_b = {"Authorization": f"Bearer {tenant_b['admin_key']}"}

    reply_resp = await client.post(
        f"/v1/handoffs/{handoff_id}/reply", json={"content": "hi"}, headers=headers_b
    )
    assert reply_resp.status_code == 404

    resolve_resp = await client.post(
        f"/v1/handoffs/{handoff_id}/resolve",
        json={"hand_back_to_bot": True},
        headers=headers_b,
    )
    assert resolve_resp.status_code == 404


async def test_tenant_b_usage_totals_are_unaffected_by_tenant_as_activity(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    await _make_conversation_and_handoff(client, tenant_a)

    from datetime import UTC, datetime, timedelta

    today = datetime.now(UTC).date()
    resp = await client.get(
        "/v1/usage",
        params={"from": (today - timedelta(days=1)).isoformat(), "to": today.isoformat()},
        headers={"Authorization": f"Bearer {tenant_b['admin_key']}"},
    )
    assert resp.status_code == 200
    assert resp.json()["totals"]["conversations"] == 0
    assert resp.json()["totals"]["escalations"] == 0


async def test_tenant_b_vault_is_independent_of_tenant_as(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    tenant_a_id = uuid.UUID(tenant_a["tenant_id"])
    tenant_b_id = uuid.UUID(tenant_b["tenant_id"])

    vault = VaultService()
    placeholder_a = await vault.get_or_create_placeholder(tenant_a_id, "phone_in", "9876543210")

    # Tenant B has never vaulted anything -- resolving tenant A's own
    # placeholder string under tenant B's id must find nothing (RLS scopes
    # the lookup to tenant B's own, empty, set of rows).
    resolved_as_b = await vault.resolve(tenant_b_id, placeholder_a)
    assert resolved_as_b is None
