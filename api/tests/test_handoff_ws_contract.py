"""The full handoff loop over the real stack: escalate (via a real chat
turn) -> `handoff.created` on the admin WS -> claim -> reply -> the
customer's own `/v1/chat/ws` gets `human.message` live -> resolve
(hand_back_to_bot) -> the customer's WS gets `handoff.ended` -> the bot
answers again on the next turn. Matches this phase's own prompt example
("Symptom question handed off, phone number masked end to end...") and
its Tool Guidelines ("Run this as an integration test").
"""

import re

import httpx
from httpx_ws import aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport

from app.contracts.testing import FakeLLM, FakeLLMRule
from app.main import app


async def _drain_until(ws, type_: str, timeout_messages: int = 50) -> dict:
    for _ in range(timeout_messages):
        msg = await ws.receive_json()
        if msg.get("type") == type_:
            return msg
    raise AssertionError(f"never received a {type_!r} message")


async def test_full_handoff_loop_over_both_websockets(
    client: httpx.AsyncClient, tenant_factory, fake_llm: FakeLLM
) -> None:
    tenant = await tenant_factory()
    admin_headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    fake_llm.rules = [
        FakeLLMRule(
            pattern=re.compile(r"\[\[ROUTE\]\]", re.S), parsed={"intent": "human_requested"}
        ),
    ]

    ws_transport = ASGIWebSocketTransport(app=app)
    async with httpx.AsyncClient(transport=ws_transport, base_url="http://test") as ws_client:
        # 1. Open the admin inbox WS *before* the turn runs, so it can't
        # miss the handoff.created event.
        async with aconnect_ws(
            f"/v1/handoffs/ws?key={tenant['admin_key']}", ws_client
        ) as admin_ws:
            # 2. Customer sends "I want to talk to a human" over their own
            # chat WS -- phone number must be masked end to end.
            async with aconnect_ws(
                f"/v1/chat/ws?key={tenant['admin_key']}", ws_client
            ) as customer_ws:
                await customer_ws.send_json(
                    {
                        "type": "user.message",
                        "text": "my number is 98250 12345, connect me to a human please",
                        "client_msg_id": "turn-1",
                    }
                )
                final = await _drain_until(customer_ws, "message.final")
                conversation_id = final["result"]["conversation_id"]
                assert final["result"]["handed_off"] is True

            # 3. The raw phone number never reached the LLM.
            for call in fake_llm.calls:
                for message in call.messages:
                    assert "98250 12345" not in message.content
                    assert "9825012345" not in message.content

            # 4. The admin inbox WS got handoff.created live.
            created = await _drain_until(admin_ws, "handoff.created")
            handoff = created["handoff"]
            assert handoff["conversation_id"] == conversation_id
            assert handoff["status"] == "open"
            handoff_id = handoff["id"]

        # 5. Claim it.
        claim_resp = await client.post(
            f"/v1/handoffs/{handoff_id}/claim",
            json={"agent_name": "sam"},
            headers=admin_headers,
        )
        assert claim_resp.status_code == 200, claim_resp.text

        # 6. Reconnect both sockets for the reply/resolve phase.
        async with (
            aconnect_ws(f"/v1/handoffs/ws?key={tenant['admin_key']}", ws_client) as admin_ws2,
            aconnect_ws(
                f"/v1/chat/ws?key={tenant['admin_key']}&conversation_id={conversation_id}",
                ws_client,
            ) as customer_ws2,
        ):
            reply_resp = await client.post(
                f"/v1/handoffs/{handoff_id}/reply",
                json={"content": "Hi, this is Sam -- how can I help?"},
                headers=admin_headers,
            )
            assert reply_resp.status_code == 200, reply_resp.text

            # 7. The customer's own WS gets human.message live.
            human_msg = await _drain_until(customer_ws2, "human.message")
            assert human_msg["text"] == "Hi, this is Sam -- how can I help?"
            assert human_msg["agent_name"] == "sam"

            # 8. The admin inbox also sees the reply as conversation.message.
            conv_msg = await _drain_until(admin_ws2, "conversation.message")
            assert conv_msg["conversation_id"] == conversation_id
            assert conv_msg["message"]["role"] == "human_agent"

            # 9. Resolve, handing back to the bot.
            resolve_resp = await client.post(
                f"/v1/handoffs/{handoff_id}/resolve",
                json={"hand_back_to_bot": True},
                headers=admin_headers,
            )
            assert resolve_resp.status_code == 200, resolve_resp.text
            assert resolve_resp.json()["status"] == "resolved"

            # 10. The customer's WS gets handoff.ended live.
            await _drain_until(customer_ws2, "handoff.ended")

            # 11. The admin inbox sees handoff.updated (status=resolved).
            updated = await _drain_until(admin_ws2, "handoff.updated")
            assert updated["handoff"]["status"] == "resolved"

    # 12. The bot answers again on the next turn (no longer paused).
    fake_llm.rules = [
        FakeLLMRule(pattern=re.compile(r"\[\[ROUTE\]\]", re.S), parsed={"intent": "small_talk"}),
        FakeLLMRule(
            pattern=re.compile(r"\[\[PLAN\]\]", re.S),
            text="Glad I could help!",
            parsed={"confidence": 0.9},
        ),
    ]
    resp = await client.post(
        "/v1/chat/messages",
        json={
            "conversation_id": conversation_id,
            "text": "thanks!",
            "client_msg_id": "turn-2",
        },
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["handed_off"] is False
    assert result["text"] == "Glad I could help!"
