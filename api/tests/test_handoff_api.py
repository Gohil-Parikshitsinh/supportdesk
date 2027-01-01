"""`GET/POST /v1/handoffs...` contract tests -- real Postgres, real
`ProductionHandoffService` (via `app.contracts.registry.get_handoff_service()`,
the actual object the agent graph's `handoff` node talks to), going
through the real HTTP layer (auth, RLS, the router) rather than calling
the service directly."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.contracts.registry import get_handoff_service
from app.db.session import get_session_factory, set_tenant_context
from app.models.handoff import Handoff, HandoffStatus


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


async def test_concurrent_claims_by_two_agents_exactly_one_wins(
    client: httpx.AsyncClient, tenant_factory, fake_llm, monkeypatch
) -> None:
    """W4A-007: real-Postgres concurrency test. Fires two real, concurrent
    `claim()` calls (each its own `ProductionHandoffService`, each
    opening its own real `AsyncSession`/connection from the real pool --
    see `VaultService`-style `self._session_factory()` per call) at the
    same `open` handoff with two different agent names.

    A plain `asyncio.gather` on two fast local calls against the same
    event loop often doesn't reliably hit the actual race window (one
    call's whole SELECT-mutate-COMMIT can complete before the other even
    starts its first query) -- so this pins both calls' *first* DB read
    of the handoff to an explicit barrier (`asyncio.Event`, released only
    once both have reached it), deterministically reproducing "both
    calls have read the handoff before either one's write lands"
    regardless of real-world timing. That's exactly the pre-fix bug's
    race window (`claim()` used to decide "open, so claim it" from that
    very read); the atomic conditional `UPDATE ... WHERE status = 'open'`
    fix doesn't care when that read happened -- the actual
    synchronization point is the UPDATE itself -- so forcing the barrier
    there is a fair, deterministic test of *both* versions: the pre-fix
    code visibly lets both "succeed" once released, the fix still
    guarantees exactly one success and one clean `HandoffConflictError`
    (409 at the router)."""
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)
    handoff_id = await _escalate(tenant_id, conversation_id)

    from app.handoff.service import HandoffConflictError, ProductionHandoffService

    service_a = ProductionHandoffService()
    service_b = ProductionHandoffService()
    original_get_a = service_a._get
    original_get_b = service_b._get
    arrivals = 0
    both_arrived = asyncio.Event()

    async def _barrier_get(original: Any, session: Any, hid: uuid.UUID) -> Any:
        nonlocal arrivals
        result = await original(session, hid)
        arrivals += 1
        if arrivals >= 2:
            both_arrived.set()
        await both_arrived.wait()
        return result

    monkeypatch.setattr(service_a, "_get", lambda s, h: _barrier_get(original_get_a, s, h))
    monkeypatch.setattr(service_b, "_get", lambda s, h: _barrier_get(original_get_b, s, h))

    async def _claim(service: ProductionHandoffService, agent_name: str) -> dict[str, Any] | str:
        try:
            return await service.claim(tenant_id, handoff_id, agent_name)
        except HandoffConflictError as exc:
            return f"conflict: {exc.assigned_to}"

    results = await asyncio.gather(
        _claim(service_a, "sam"), _claim(service_b, "alex")
    )
    outcomes = sorted(("conflict" if isinstance(r, str) else "won") for r in results)
    assert outcomes == ["conflict", "won"], results

    winner = next(r for r in results if isinstance(r, dict))
    loser = next(r for r in results if isinstance(r, str))
    assert winner["assigned_to"] in ("sam", "alex")
    assert loser == f"conflict: {winner['assigned_to']}"

    # And the DB itself agrees -- exactly one claimant, not whichever
    # call's write happened to run last.
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        handoff = await session.get(Handoff, handoff_id)
        assert handoff is not None
        assert handoff.status == HandoffStatus.claimed
        assert handoff.assigned_to == winner["assigned_to"]

    # And the HTTP layer reports the loser's outcome as a clean 409, not
    # a silent overwrite or a 500.
    http_resp = await client.post(
        f"/v1/handoffs/{handoff_id}/claim",
        json={"agent_name": "someone-else"},
        headers=tenant["headers"],
    )
    assert http_resp.status_code == 409, http_resp.text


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


async def test_pagination_with_colliding_created_at_sees_every_row_exactly_once(
    client: httpx.AsyncClient, tenant_factory, fake_llm
) -> None:
    """W4A-008: seeds several handoffs with the exact same `created_at`
    (deliberately colliding -- a small page size makes this a near-
    certainty in real traffic too, any burst of escalations in the same
    second), then pages through with a small page size and asserts every
    row is seen exactly once. The pre-fix cursor (`created_at` alone)
    would, on hitting a page boundary that falls inside this group of
    colliding timestamps, exclude every remaining row at that exact
    timestamp (`WHERE created_at < cursor`) -- silently dropping rows
    rather than ever re-showing or skipping just one."""
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(client, tenant)

    same_ts = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=1)
    session_factory = get_session_factory()
    handoff_ids: list[uuid.UUID] = []
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        for i in range(5):
            handoff = Handoff(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                reason=f"seed-{i}",
                confidence=0.5,
                status=HandoffStatus.open,
                created_at=same_ts,  # deliberately colliding across all 5 rows
            )
            session.add(handoff)
            await session.flush()
            handoff_ids.append(handoff.id)
        await session.commit()

    seen: list[str] = []
    cursor: str | None = None
    for _ in range(10):  # generous upper bound on the number of pages
        params = {"limit": "2"}
        if cursor:
            params["cursor"] = cursor
        resp = await client.get("/v1/handoffs", params=params, headers=tenant["headers"])
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body["items"]) <= 2
        seen.extend(item["id"] for item in body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert len(seen) == len(set(seen)) == 5, seen
    assert set(seen) == {str(h) for h in handoff_ids}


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
