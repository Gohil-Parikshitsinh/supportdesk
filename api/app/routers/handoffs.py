"""`GET/POST /v1/handoffs...`, `WS /v1/handoffs/ws` -- see
docs/CONTRACTS.md "Phase 5: handoff" for the exact endpoint contract this
router matches. Admin-scope only (same `require_scope(ADMIN_SCOPE)`
pattern as `app/routers/conversations.py`): the handoff inbox is an
internal support-team tool, never reachable by a widget key.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.auth import AuthContext, require_scope
from app.core.errors import AppError
from app.core.redis import get_redis
from app.core.security import ADMIN_SCOPE, hash_api_key
from app.db.session import get_session_factory
from app.handoff.service import (
    HandoffConflictError,
    HandoffNotFoundError,
    ProductionHandoffService,
    handoffs_channel_for,
)
from app.models.handoff import HandoffStatus
from app.schemas.common import error_responses

router = APIRouter(prefix="/v1/handoffs", tags=["handoffs"])

_service = ProductionHandoffService()


class HandoffOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    reason: str
    confidence: float | None
    summary: str | None
    status: str
    assigned_to: str | None
    created_at: datetime
    claimed_at: datetime | None
    resolved_at: datetime | None
    customer_ref: str | None
    last_message_preview: str | None


class HandoffListResponse(BaseModel):
    items: list[HandoffOut]
    next_cursor: str | None


class ClaimRequest(BaseModel):
    agent_name: str = Field(min_length=1, max_length=200)


class ReplyRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class ReplyResponse(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    created_at: datetime


class ResolveRequest(BaseModel):
    hand_back_to_bot: bool = True


DEFAULT_PAGE_SIZE = 20


def _encode_cursor(value: tuple[datetime, uuid.UUID]) -> str:
    """W4A-008: the opaque `next_cursor` string carries `(created_at,
    id)`, not `created_at` alone -- see
    `ProductionHandoffService.list_handoffs`'s own docstring for why
    `created_at` alone can skip rows."""
    created_at, handoff_id = value
    return f"{created_at.isoformat()}|{handoff_id}"


def _decode_cursor(raw: str) -> tuple[datetime, uuid.UUID]:
    ts_part, sep, id_part = raw.rpartition("|")
    if not sep:
        raise ValueError("Invalid cursor")
    return datetime.fromisoformat(ts_part), uuid.UUID(id_part)


@router.get("", response_model=HandoffListResponse, responses=error_responses(401, 403))
async def list_handoffs(
    status_filter: str | None = Query(default=None, alias="status"),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=100),
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
) -> HandoffListResponse:
    parsed_status: HandoffStatus | None = None
    if status_filter is not None:
        try:
            parsed_status = HandoffStatus(status_filter)
        except ValueError as exc:
            raise AppError(400, "validation_error", f"Invalid status: {status_filter!r}") from exc

    parsed_cursor: tuple[datetime, uuid.UUID] | None = None
    if cursor:
        try:
            parsed_cursor = _decode_cursor(cursor)
        except ValueError as exc:
            raise AppError(400, "validation_error", "Invalid cursor") from exc

    items, next_cursor = await _service.list_handoffs(
        auth.tenant_id, status=parsed_status, cursor=parsed_cursor, limit=limit
    )
    return HandoffListResponse(
        items=[HandoffOut(**item) for item in items],
        next_cursor=_encode_cursor(next_cursor) if next_cursor else None,
    )


@router.post(
    "/{handoff_id}/claim", response_model=HandoffOut, responses=error_responses(401, 403, 404, 409)
)
async def claim_handoff(
    handoff_id: uuid.UUID,
    body: ClaimRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
) -> HandoffOut:
    try:
        result = await _service.claim(auth.tenant_id, handoff_id, body.agent_name)
    except HandoffNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Handoff not found") from exc
    except HandoffConflictError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "conflict",
            str(exc),
            details={"assigned_to": exc.assigned_to},
        ) from exc
    return HandoffOut(**result)


@router.post(
    "/{handoff_id}/reply",
    response_model=ReplyResponse,
    responses=error_responses(401, 403, 404, 409),
)
async def reply_to_handoff(
    handoff_id: uuid.UUID,
    body: ReplyRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
) -> ReplyResponse:
    try:
        result = await _service.reply(auth.tenant_id, handoff_id, body.content)
    except HandoffNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Handoff not found") from exc
    except HandoffConflictError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "conflict", str(exc)) from exc
    return ReplyResponse(**result)


@router.post(
    "/{handoff_id}/resolve",
    response_model=HandoffOut,
    responses=error_responses(401, 403, 404, 409),
)
async def resolve_handoff(
    handoff_id: uuid.UUID,
    body: ResolveRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
) -> HandoffOut:
    try:
        result = await _service.resolve(
            auth.tenant_id, handoff_id, hand_back_to_bot=body.hand_back_to_bot
        )
    except HandoffNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Handoff not found") from exc
    except HandoffConflictError as exc:
        raise AppError(status.HTTP_409_CONFLICT, "conflict", str(exc)) from exc
    return HandoffOut(**result)


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------


async def _authenticate_admin_ws(raw_key: str | None) -> AuthContext | None:
    """Mirrors `app.routers.chat._authenticate_ws`, additionally requiring
    `ADMIN_SCOPE` -- a widget key must never reach the handoff inbox."""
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
    scopes = list(row["scopes"] or [])
    if ADMIN_SCOPE not in scopes:
        return None
    return AuthContext(key_id=row["key_id"], tenant_id=row["tenant_id"], scopes=scopes)


@asynccontextmanager
async def _handoffs_relay(websocket: WebSocket, tenant_id: uuid.UUID) -> AsyncIterator[None]:
    redis = get_redis()
    pubsub = redis.pubsub()
    await pubsub.subscribe(handoffs_channel_for(tenant_id))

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


@router.websocket("/ws")
async def handoffs_ws(websocket: WebSocket) -> None:
    auth = await _authenticate_admin_ws(websocket.query_params.get("key"))
    if auth is None:
        await websocket.close(code=4401, reason="unauthorized")
        return

    await websocket.accept()
    try:
        async with _handoffs_relay(websocket, auth.tenant_id):
            while True:
                # This WS is server -> client only (every event is a
                # relay of something a REST call already did) -- just
                # keep the connection open and notice a client disconnect.
                await websocket.receive_text()
    except WebSocketDisconnect:
        pass
