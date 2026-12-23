"""W4A-005: turn-local usage counters (`usage_input_tokens`/
`usage_output_tokens`/`tool_call_count` in `app/agent/graph.py`'s
`AgentState`) must reset at the START of each new turn, not just once
per conversation.

Root cause: the LangGraph checkpointer persists `AgentState` *across*
turns of the same conversation (keyed by `thread_id` = conversation_id --
see `app/agent/checkpointer.py`), and any state key a turn's `guard_node`
doesn't explicitly overwrite survives from the previous turn's final
checkpoint. `guard_node` already resets several other turn-scoped keys
this exact way (`tool_loop_count`, `actions`, `citations`, ...) but used
to leave `usage_input_tokens`/`usage_output_tokens` alone -- so
`route_node`/`plan_node`'s `state.get("usage_input_tokens", 0) +
response.usage.input_tokens` kept accumulating turn 1's total into turn
2's, turn 2's into turn 3's, and so on, forever inflating the
`usage_events` row `run_turn` writes for every later turn.
"""

import re
import uuid

import httpx
from sqlalchemy import select

from app.contracts.testing import FakeLLM, FakeLLMRule
from app.db.session import get_session_factory, set_tenant_context
from app.models.usage_event import UsageEvent


def _expected_input_tokens_for(fake_llm: FakeLLM) -> int:
    """Recomputes, independently of graph.py, the same per-call input-
    token count `FakeLLM.complete` itself used (`sum(len(m.content.split())
    for m in messages)`) over every call recorded since `fake_llm.calls`
    was last cleared -- i.e. exactly what one turn's own route+plan calls
    should sum to, with no influence at all from any earlier turn."""
    return sum(
        sum(len(m.content.split()) for m in call.messages) for call in fake_llm.calls
    )


async def test_turn_2_usage_is_not_turn_1_plus_turn_2(
    client: httpx.AsyncClient, tenant_factory, fake_llm: FakeLLM
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])

    fake_llm.rules = [
        FakeLLMRule(pattern=re.compile(r"\[\[ROUTE\]\]", re.S), parsed={"intent": "small_talk"}),
        FakeLLMRule(
            pattern=re.compile(r"\[\[PLAN\]\]", re.S),
            text="Hi! How can I help?",
            parsed={"answer": "Hi! How can I help?", "confidence": 0.9},
        ),
    ]

    first = await client.post(
        "/v1/chat/messages",
        json={"text": "hello there", "client_msg_id": "usage-turn-1"},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    conversation_id = first.json()["conversation_id"]

    fake_llm.calls = []  # isolate turn 2's own calls for the expectation below

    second = await client.post(
        "/v1/chat/messages",
        json={
            "conversation_id": conversation_id,
            "text": "hi again, a bit more to say this time",
            "client_msg_id": "usage-turn-2",
        },
        headers=headers,
    )
    assert second.status_code == 200, second.text

    expected_turn_2_input_tokens = _expected_input_tokens_for(fake_llm)
    assert expected_turn_2_input_tokens > 0

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        rows = (
            await session.execute(
                select(UsageEvent.quantity)
                .where(
                    UsageEvent.conversation_id == uuid.UUID(conversation_id),
                    UsageEvent.kind == "llm_input_tokens",
                )
                .order_by(UsageEvent.occurred_at)
            )
        ).scalars().all()

    assert len(rows) == 2, rows
    turn_1_quantity, turn_2_quantity = rows

    # The literal bug: turn 2's recorded usage was turn_1 + turn_2's own,
    # not just turn_2's own.
    assert turn_2_quantity != turn_1_quantity + expected_turn_2_input_tokens
    assert turn_2_quantity == expected_turn_2_input_tokens
