"""Definition of Done: tenant A can never read, chat into, or trigger
tools for tenant B's conversations (Phase 4 features on top of Phase 0's
RLS foundation) -- see api/tests/test_tenant_isolation.py (Phase 0) and
test_phase2_tenant_isolation.py (Phase 2) for the equivalent coverage of
earlier phases.
"""

import re
import uuid

import httpx

from app.contracts.testing import FakeLLM, FakeLLMRule
from app.db.session import get_session_factory, set_tenant_context
from app.models.action import Action
from app.models.conversation import Conversation
from app.models.message import Message


async def _start_conversation(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    fake_llm: FakeLLM,
    text: str,
    client_msg_id: str,
) -> dict:
    fake_llm.rules = [
        FakeLLMRule(pattern=re.compile(r"\[\[ROUTE\]\]", re.S), parsed={"intent": "small_talk"}),
        FakeLLMRule(
            pattern=re.compile(r"\[\[PLAN\]\]", re.S), text="Hi there!", parsed={"confidence": 0.9}
        ),
    ]
    resp = await client.post(
        "/v1/chat/messages",
        json={"text": text, "client_msg_id": client_msg_id},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_tenant_b_cannot_continue_tenant_as_conversation(
    client: httpx.AsyncClient, tenant_factory, fake_llm: FakeLLM
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    headers_a = {"Authorization": f"Bearer {tenant_a['admin_key']}"}
    headers_b = {"Authorization": f"Bearer {tenant_b['admin_key']}"}

    result_a = await _start_conversation(client, headers_a, fake_llm, "hello", "a-1")

    resp = await client.post(
        "/v1/chat/messages",
        json={
            "conversation_id": result_a["conversation_id"],
            "text": "can I see this?",
            "client_msg_id": "b-1",
        },
        headers=headers_b,
    )
    assert resp.status_code == 404


async def test_tenant_b_cannot_list_or_read_tenant_as_conversations(
    client: httpx.AsyncClient, tenant_factory, fake_llm: FakeLLM
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    headers_a = {"Authorization": f"Bearer {tenant_a['admin_key']}"}
    headers_b = {"Authorization": f"Bearer {tenant_b['admin_key']}"}

    result_a = await _start_conversation(client, headers_a, fake_llm, "hello", "a-1")

    b_list = await client.get("/v1/conversations", headers=headers_b)
    assert b_list.status_code == 200
    assert b_list.json()["conversations"] == []

    b_detail = await client.get(
        f"/v1/conversations/{result_a['conversation_id']}", headers=headers_b
    )
    assert b_detail.status_code == 404


async def test_tenant_b_sees_none_of_tenant_as_messages_or_actions_at_the_db_level(
    client: httpx.AsyncClient, tenant_factory, fake_llm: FakeLLM
) -> None:
    """Belt-and-suspenders: even a direct, tenant-B-scoped query (not
    just the HTTP API) returns nothing for A's rows -- RLS itself, not
    just the router's own filtering."""
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    headers_a = {"Authorization": f"Bearer {tenant_a['admin_key']}"}

    await _start_conversation(client, headers_a, fake_llm, "hello", "a-1")

    session_factory = get_session_factory()
    tenant_b_id = uuid.UUID(tenant_b["tenant_id"])
    async with session_factory() as session:
        await set_tenant_context(session, tenant_b_id)
        conversations = (await session.execute(Conversation.__table__.select())).fetchall()
        messages = (await session.execute(Message.__table__.select())).fetchall()
        actions = (await session.execute(Action.__table__.select())).fetchall()
        assert conversations == []
        assert messages == []
        assert actions == []
