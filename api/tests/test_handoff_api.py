"""`GET/POST /v1/handoffs...` contract tests -- real Postgres, real
`ProductionHandoffService` (via `app.contracts.registry.get_handoff_service()`,
the actual object the agent graph's `handoff` node talks to), going
through the real HTTP layer (auth, RLS, the router) rather than calling
the service directly."""

import uuid

import httpx

from app.contracts.registry import get_handoff_service


async def _escalate(
    tenant_id: uuid.UUID, conversation_id: uuid.UUID, reason: str = "test"
) -> uuid.UUID:
    service = get_handoff_service()
    return await service.escalate(tenant_id, conversation_id, reason, 0.4, f"summary: {reason}")


async def _make_conversation(client: httpx.AsyncClient, tenant: dict) -> uuid.UUID:
    resp = await client.post(
        "/v1/chat/messages",
        json={"text": "hi", "client_msg_id": "seed-1"},
        headers=tenant["headers"],
    )
    assert resp.status_code == 200, resp.text
    return uuid.UUID(resp.json()["conversation_id"])


async def test_list_handoffs_returns_the_contract_shape(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    conversation_id = await _make_conversation(client, tenant)
    tenant_id = uuid.UUID(tenant["tenant_id"])
    await _escalate(tenant_id, conversation_id, "Customer asked for a human.")

    resp = await client.get("/v1/handoffs", headers=tenant["headers"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["items"]) == 1
    item = body["items"][0]
    for key in (
        "id", "conversation_id", "reason", "confidence", "status", "assigned_to",
        "created_at", "claimed_at", "resolved_at", "customer_ref", "last_message_preview",
    ):
        assert key in item
    assert item["status"] == "open"
    assert item["reason"] == "Customer asked for a human."
    assert item["assigned_to"] is None
    assert item["claimed_at"] is None


async def test_list_handoffs_filters_by_status(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)

    await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "sam"}, headers=tenant["headers"]
    )

    open_resp = await client.get("/v1/handoffs?status=open", headers=tenant["headers"])
    claimed_resp = await client.get("/v1/handoffs?status=claimed", headers=tenant["headers"])
    assert open_resp.json()["items"] == []
    assert len(claimed_resp.json()["items"]) == 1


async def test_claim_then_claim_again_by_a_different_agent_is_409(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)

    first = await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "sam"}, headers=tenant["headers"]
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "claimed"
    assert first.json()["assigned_to"] == "sam"

    second = await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "alex"}, headers=tenant["headers"]
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["details"]["assigned_to"] == "sam"


async def test_reclaiming_by_the_same_agent_is_idempotent(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)

    first = await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "sam"}, headers=tenant["headers"]
    )
    second = await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "sam"}, headers=tenant["headers"]
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["assigned_to"] == "sam"


async def test_claim_unknown_handoff_is_404(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    resp = await client.post(
        f"/v1/handoffs/{uuid.uuid4()}/claim",
        json={"agent_name": "sam"},
        headers=tenant["headers"],
    )
    assert resp.status_code == 404, resp.text


async def test_reply_before_claiming_is_409(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)

    resp = await client.post(
        f"/v1/handoffs/{handoff_id}/reply",
        json={"content": "Hi, I can help with that."},
        headers=tenant["headers"],
    )
    assert resp.status_code == 409, resp.text


async def test_reply_after_claim_stores_a_human_agent_message(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)
    await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "sam"}, headers=tenant["headers"]
    )

    resp = await client.post(
        f"/v1/handoffs/{handoff_id}/reply",
        json={"content": "Hi, I can help with that."},
        headers=tenant["headers"],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["role"] == "human_agent"
    assert body["content"] == "Hi, I can help with that."
    assert body["conversation_id"] == str(conversation_id)


async def test_resolve_hand_back_to_bot_reopens_the_conversation_to_bot(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)
    await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "sam"}, headers=tenant["headers"]
    )

    resp = await client.post(
        f"/v1/handoffs/{handoff_id}/resolve",
        json={"hand_back_to_bot": True},
        headers=tenant["headers"],
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "resolved"

    service = get_handoff_service()
    assert await service.is_bot_paused(tenant_id, conversation_id) is False


async def test_resolve_without_hand_back_closes_the_conversation(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    from app.db.session import get_session_factory, set_tenant_context
    from app.models.conversation import Conversation, ConversationStatus

    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)
    await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "sam"}, headers=tenant["headers"]
    )

    resp = await client.post(
        f"/v1/handoffs/{handoff_id}/resolve",
        json={"hand_back_to_bot": False},
        headers=tenant["headers"],
    )
    assert resp.status_code == 200, resp.text

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.status == ConversationStatus.closed


async def test_resolve_twice_is_409(client: httpx.AsyncClient, tenant_factory, fake_llm) -> None:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)

    first = await client.post(
        f"/v1/handoffs/{handoff_id}/resolve",
        json={"hand_back_to_bot": True},
        headers=tenant["headers"],
    )
    second = await client.post(
        f"/v1/handoffs/{handoff_id}/resolve",
        json={"hand_back_to_bot": True},
        headers=tenant["headers"],
    )
    assert first.status_code == 200
    assert second.status_code == 409


async def test_widget_key_cannot_reach_handoffs(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    widget_resp = await client.post(
        "/v1/api-keys",
        json={"name": "widget key", "admin": False},
        headers={"Authorization": f"Bearer {tenant['admin_key']}"},
    )
    assert widget_resp.status_code == 201, widget_resp.text
    widget_key = widget_resp.json()["key"]

    resp = await client.get(
        "/v1/handoffs", headers={"Authorization": f"Bearer {widget_key}"}
    )
    assert resp.status_code == 403, resp.text


async def test_every_state_change_writes_an_audit_log_row(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    from sqlalchemy import select

    from app.db.session import get_session_factory, set_tenant_context
    from app.models.audit_log import AuditLog

    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)

    await client.post(
        f"/v1/handoffs/{handoff_id}/claim", json={"agent_name": "sam"}, headers=tenant["headers"]
    )
    await client.post(
        f"/v1/handoffs/{handoff_id}/reply", json={"content": "hi"}, headers=tenant["headers"]
    )
    await client.post(
        f"/v1/handoffs/{handoff_id}/resolve",
        json={"hand_back_to_bot": True},
        headers=tenant["headers"],
    )

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        result = await session.execute(
            select(AuditLog.action).where(AuditLog.target == str(handoff_id))
        )
        actions = {row[0] for row in result.all()}

    assert actions == {
        "handoff.created",
        "handoff.claimed",
        "handoff.reply",
        "handoff.resolved",
    }
