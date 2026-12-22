"""POST /v1/chat/messages and WS /v1/chat/ws -- see docs/CONTRACTS.md
"Phase 4: chat APIs". Usable by either key scope (admin, for the
dashboard's chat playground; widget, for the embeddable widget) -- only
`GET /v1/conversations[...]` (app/routers/conversations.py) is
admin-only, per the prompt's own endpoint list.

`message.delta` is **not** real token-by-token model streaming (every
`LLMClient.complete()` call in this phase is non-streaming -- see
docs/DECISIONS.md P4-005): the WS handler computes the full `TurnResult`
first, then re-chunks `result.text` into word-sized `message.delta`
events before `message.final`, so the wire contract and the frontend's
streaming UI are both real and testable even though the underlying LLM
call isn't itself a stream.
"""

import asyncio
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.ws_messages import (
    WSAgentStep,
    WSErrorMessage,
    WSHandoffStarted,
    WSMessageDelta,
    WSMessageFinal,
)
from app.contracts.handoff import redis_channel_for
from app.contracts.models import TurnResult
from app.core.auth import AuthContext, get_current_auth
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.redis import get_redis
from app.core.security import hash_api_key
from app.db.session import get_db, get_session_factory, set_tenant_context
from app.models.tenant import Tenant
from app.schemas.common import error_responses
from app.services.conversations.service import ConversationNotFoundError, run_turn

router = APIRouter(prefix="/v1/chat", tags=["chat"])


class ChatMessageRequest(BaseModel):
    conversation_id: uuid.UUID | None = None
    text: str = Field(min_length=1, max_length=4000)
    customer_ref: str | None = None
    client_msg_id: str = Field(min_length=1, max_length=200)


async def _tenant_slug(session: AsyncSession, tenant_id: uuid.UUID) -> str:
    result = await session.execute(select(Tenant.slug).where(Tenant.id == tenant_id))
    return result.scalar_one()


@router.post("/messages", response_model=TurnResult, responses=error_responses(401, 403, 404))
async def post_chat_message(
    body: ChatMessageRequest,
    auth: AuthContext = Depends(get_current_auth),
    session: AsyncSession = Depends(get_db),
) -> TurnResult:
    tenant_slug = await _tenant_slug(session, auth.tenant_id)
    try:
        return await run_turn(
            session,
            tenant_id=auth.tenant_id,
            tenant_slug=tenant_slug,
            conversation_id=body.conversation_id,
            text=body.text,
            customer_ref=body.customer_ref,
            client_msg_id=body.client_msg_id,
        )
    except ConversationNotFoundError as exc:
        raise AppError(404, "not_found", "Conversation not found") from exc


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------


async def _authenticate_ws(raw_key: str | None) -> AuthContext | None:
    """Mirrors `app.core.auth.get_current_auth`'s `resolve_api_key()` call,
    but reads the key from `?key=` (a WebSocket handshake has no
    Authorization header from a browser client) rather than a Bearer
    header, and runs before `websocket.accept()` so a bad key never opens
    the socket at all."""
    if not raw_key:
        return None
    key_hash = hash_api_key(raw_key)
    session_factory = get_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text("SELECT key_id, tenant_id, scopes, revoked_at FROM resolve_api_key(:key_hash)"),
            {"key_hash": key_hash},
        )
        row = result.mappings().first()
    if row is None or row["revoked_at"] is not None:
        return None
    return AuthContext(
        key_id=row["key_id"], tenant_id=row["tenant_id"], scopes=list(row["scopes"] or [])
    )


@asynccontextmanager
async def _redis_relay(websocket: WebSocket, conversation_id: uuid.UUID) -> AsyncIterator[None]:
    """Relays whatever is published to `conv:{conversation_id}` (a human
    agent's reply, a handoff.ended -- see `app/agent/handoff.py` and
    docs/DECISIONS.md P4-003/CONTRACTS.md) straight onto the socket, for
    the lifetime of this connection."""
    redis = get_redis()
    pubsub = redis.pubsub()
    await pubsub.subscribe(redis_channel_for(conversation_id))

    async def _listen() -> None:
        async for message in pubsub.listen():
            if message["type"] != "message":
                continue
            await websocket.send_text(message["data"])

    task = asyncio.create_task(_listen())
    try:
        yield
    finally:
        task.cancel()
        await pubsub.unsubscribe()
        await pubsub.aclose()  # type: ignore[no-untyped-call]


async def _heartbeat(websocket: WebSocket) -> None:
    interval = get_settings().chat_ws_heartbeat_seconds
    while True:
        await asyncio.sleep(interval)
        await websocket.send_json({"type": "ping"})


def _rate_limited(window: deque[float], now: float) -> bool:
    settings = get_settings()
    while window and now - window[0] > settings.chat_ws_rate_limit_window_seconds:
        window.popleft()
    window.append(now)
    return len(window) > settings.chat_ws_rate_limit_messages


async def _run_one_turn(
    *, auth: AuthContext, conversation_id: uuid.UUID | None, raw: dict[str, Any]
) -> TurnResult:
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, auth.tenant_id)
        tenant_slug = await _tenant_slug(session, auth.tenant_id)
        return await run_turn(
            session,
            tenant_id=auth.tenant_id,
            tenant_slug=tenant_slug,
            conversation_id=conversation_id,
            text=str(raw.get("text", "")),
            customer_ref=raw.get("customer_ref"),
            client_msg_id=str(raw.get("client_msg_id", "")),
        )


@router.websocket("/ws")
async def chat_ws(websocket: WebSocket, conversation_id: uuid.UUID | None = None) -> None:
    auth = await _authenticate_ws(websocket.query_params.get("key"))
    if auth is None:
        await websocket.close(code=4401, reason="unauthorized")
        return

    await websocket.accept()
    current_conversation_id = conversation_id
    rate_window: deque[float] = deque()
    heartbeat_task = asyncio.create_task(_heartbeat(websocket))
    relay_cm: Any = None

    try:
        if current_conversation_id is not None:
            relay_cm = _redis_relay(websocket, current_conversation_id)
            await relay_cm.__aenter__()

        while True:
            raw = await websocket.receive_json()
            if raw.get("type") != "user.message":
                continue

            if _rate_limited(rate_window, time.monotonic()):
                await websocket.send_json(
                    WSErrorMessage(
                        code="rate_limited", message="Too many messages -- please slow down."
                    ).model_dump()
                )
                continue

            try:
                result = await _run_one_turn(
                    auth=auth, conversation_id=current_conversation_id, raw=raw
                )
            except ConversationNotFoundError:
                await websocket.send_json(
                    WSErrorMessage(code="not_found", message="Conversation not found").model_dump()
                )
                continue

            if current_conversation_id is None:
                current_conversation_id = result.conversation_id
                relay_cm = _redis_relay(websocket, current_conversation_id)
                await relay_cm.__aenter__()

            for step in result.steps:
                await websocket.send_json(
                    WSAgentStep(event=step.model_dump(mode="json")).model_dump(mode="json")
                )

            for word in result.text.split(" "):
                await websocket.send_json(WSMessageDelta(text=word + " ").model_dump())

            if result.handed_off:
                await websocket.send_json(
                    WSHandoffStarted(reason=result.handoff_reason or "").model_dump()
                )

            await websocket.send_json(WSMessageFinal(result=result).model_dump(mode="json"))
    except WebSocketDisconnect:
        pass
    finally:
        heartbeat_task.cancel()
        if relay_cm is not None:
            await relay_cm.__aexit__(None, None, None)
