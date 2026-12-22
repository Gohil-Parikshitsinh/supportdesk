"""WS /v1/chat/ws contract test: event ordering (agent.step events,
then message.final), ?key= auth.

Uses `httpx_ws.aconnect_ws` (not Starlette's sync `TestClient`): it
drives the handshake over the *same* `httpx.AsyncClient`/`ASGITransport`
and the same event loop every other async test in this suite uses.
`TestClient` spins up its own event loop in a background thread, which
breaks this process's cached async SQLAlchemy engines
(`app/db/session.py`'s `@lru_cache`d `get_engine()`) once any other test
has already bound them to pytest-asyncio's session-scoped loop.
"""

import re

import httpx
import pytest
from httpx_ws import WebSocketDisconnect, aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport

from app.contracts.testing import FakeLLM, FakeLLMRule
from app.main import app


async def test_ws_event_order_and_final_result(
    client: httpx.AsyncClient, tenant_factory, fake_llm: FakeLLM
) -> None:
    tenant = await tenant_factory()
    fake_llm.rules = [
        FakeLLMRule(pattern=re.compile(r"\[\[ROUTE\]\]", re.S), parsed={"intent": "small_talk"}),
        FakeLLMRule(
            pattern=re.compile(r"\[\[PLAN\]\]", re.S),
            text="Hello there!",
            parsed={"confidence": 0.9},
        ),
    ]

    url = f"/v1/chat/ws?key={tenant['admin_key']}"
    ws_transport = ASGIWebSocketTransport(app=app)
    async with (
        httpx.AsyncClient(transport=ws_transport, base_url="http://test") as ws_client,
        aconnect_ws(url, ws_client) as ws,
    ):
        await ws.send_json({"type": "user.message", "text": "hi", "client_msg_id": "ws-1"})

        received_types: list[str] = []
        final = None
        while final is None:
            msg = await ws.receive_json()
            received_types.append(msg["type"])
            if msg["type"] == "message.final":
                final = msg

        assert "agent.step" in received_types
        agent_steps = [t for t in received_types if t == "agent.step"]
        assert len(agent_steps) >= 2  # at least guard + route
        assert received_types.index("agent.step") < received_types.index("message.final")
        assert final["result"]["handed_off"] is False
        assert final["result"]["text"]


async def test_ws_rejects_a_bad_key() -> None:
    ws_transport = ASGIWebSocketTransport(app=app)
    async with httpx.AsyncClient(transport=ws_transport, base_url="http://test") as ws_client:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            async with aconnect_ws("/v1/chat/ws?key=sd_pub_not-a-real-key", ws_client):
                pass
        assert exc_info.value.code == 4401
