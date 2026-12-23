"""`GET /v1/usage?from=&to=` -- real Postgres, raw rows inserted directly
so the test controls exactly what "the raw events" are, then asserts the
endpoint's daily/totals numbers equal a hand-computed expectation (the
Definition of Done's "usage totals match the raw events").
"""

import uuid
from datetime import UTC, date, datetime

import httpx

from app.db.session import get_session_factory, set_tenant_context
from app.models.conversation import Conversation
from app.models.handoff import Handoff
from app.models.usage_event import UsageEvent

DAY1 = date(2025, 1, 1)
DAY2 = date(2025, 1, 2)


async def _seed(tenant_id: uuid.UUID) -> dict[str, uuid.UUID]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)

        # Day 1: two conversations, one escalated (handoff), one resolved by the bot.
        conv_bot = Conversation(tenant_id=tenant_id, channel="widget")
        conv_escalated = Conversation(tenant_id=tenant_id, channel="widget")
        session.add_all([conv_bot, conv_escalated])
        await session.flush()

        for conv in (conv_bot, conv_escalated):
            conv.created_at = datetime(2025, 1, 1, 10, 0, tzinfo=UTC)

        handoff = Handoff(
            tenant_id=tenant_id,
            conversation_id=conv_escalated.id,
            reason="test",
            confidence=0.3,
        )
        session.add(handoff)
        await session.flush()
        handoff.created_at = datetime(2025, 1, 1, 11, 0, tzinfo=UTC)

        session.add_all(
            [
                UsageEvent(
                    tenant_id=tenant_id, conversation_id=conv_bot.id,
                    kind="llm_input_tokens", quantity=100,
                    occurred_at=datetime(2025, 1, 1, 10, 5, tzinfo=UTC),
                ),
                UsageEvent(
                    tenant_id=tenant_id, conversation_id=conv_bot.id,
                    kind="llm_output_tokens", quantity=40,
                    occurred_at=datetime(2025, 1, 1, 10, 5, tzinfo=UTC),
                ),
                UsageEvent(
                    tenant_id=tenant_id, conversation_id=conv_escalated.id,
                    kind="tool_call", quantity=2,
                    occurred_at=datetime(2025, 1, 1, 11, 5, tzinfo=UTC),
                ),
            ]
        )

        # Day 2: one more conversation, resolved by the bot, plus more tokens.
        conv_day2 = Conversation(tenant_id=tenant_id, channel="widget")
        session.add(conv_day2)
        await session.flush()
        conv_day2.created_at = datetime(2025, 1, 2, 9, 0, tzinfo=UTC)

        session.add(
            UsageEvent(
                tenant_id=tenant_id, conversation_id=conv_day2.id,
                kind="llm_input_tokens", quantity=50,
                occurred_at=datetime(2025, 1, 2, 9, 5, tzinfo=UTC),
            )
        )

        await session.commit()
        return {
            "conv_bot": conv_bot.id,
            "conv_escalated": conv_escalated.id,
            "conv_day2": conv_day2.id,
        }


async def test_usage_daily_and_totals_match_the_raw_events(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    await _seed(tenant_id)

    resp = await client.get(
        "/v1/usage",
        params={"from": "2025-01-01", "to": "2025-01-02"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    by_date = {d["date"]: d for d in body["daily"]}
    assert by_date["2025-01-01"]["conversations"] == 2
    assert by_date["2025-01-01"]["resolved_by_bot"] == 1  # conv_bot had no handoff
    assert by_date["2025-01-01"]["escalations"] == 1
    assert by_date["2025-01-01"]["tool_calls"] == 2
    assert by_date["2025-01-01"]["input_tokens"] == 100
    assert by_date["2025-01-01"]["output_tokens"] == 40

    assert by_date["2025-01-02"]["conversations"] == 1
    assert by_date["2025-01-02"]["resolved_by_bot"] == 1
    assert by_date["2025-01-02"]["escalations"] == 0
    assert by_date["2025-01-02"]["input_tokens"] == 50

    totals = body["totals"]
    assert totals["conversations"] == 3
    assert totals["resolved_by_bot"] == 2
    assert totals["escalations"] == 1
    assert totals["tool_calls"] == 2
    assert totals["input_tokens"] == 150
    assert totals["output_tokens"] == 40
    assert totals["resolution_rate"] == 2 / 3


async def test_usage_fills_in_zero_days_with_no_activity(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    resp = await client.get(
        "/v1/usage",
        params={"from": "2025-01-01", "to": "2025-01-03"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [d["date"] for d in body["daily"]] == ["2025-01-01", "2025-01-02", "2025-01-03"]
    assert all(d["conversations"] == 0 for d in body["daily"])
    assert body["totals"]["resolution_rate"] == 0.0


async def test_usage_rejects_to_before_from(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    resp = await client.get(
        "/v1/usage", params={"from": "2025-01-05", "to": "2025-01-01"}, headers=headers
    )
    assert resp.status_code == 400, resp.text


async def test_usage_widget_key_is_forbidden(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    widget_resp = await client.post(
        "/v1/api-keys",
        json={"name": "widget key", "admin": False},
        headers={"Authorization": f"Bearer {tenant['admin_key']}"},
    )
    widget_key = widget_resp.json()["key"]
    resp = await client.get(
        "/v1/usage",
        params={"from": "2025-01-01", "to": "2025-01-01"},
        headers={"Authorization": f"Bearer {widget_key}"},
    )
    assert resp.status_code == 403
