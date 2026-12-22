"""GET /v1/conversations[...], admin-only -- see docs/CONTRACTS.md "Phase
4: conversations API". Widget keys never reach this router (only the
chat endpoints -- see app/routers/chat.py's module docstring).
"""

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scope
from app.core.errors import AppError
from app.core.security import ADMIN_SCOPE
from app.db.session import get_db
from app.models.action import Action
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.common import error_responses

router = APIRouter(prefix="/v1/conversations", tags=["conversations"])

DEFAULT_PAGE_SIZE = 20


class ConversationSummaryOut(BaseModel):
    id: uuid.UUID
    status: str
    channel: str
    customer_ref: str | None
    customer_label: str
    last_message_preview: str | None
    last_message_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    citations: list[dict[str, Any]]
    created_at: datetime
    steps: list[dict[str, Any]]


class ActionOut(BaseModel):
    id: uuid.UUID
    tool_name: str
    args: dict[str, Any]
    verdict: str
    reason: str | None
    result: dict[str, Any] | None
    executed_at: datetime | None
    created_at: datetime


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummaryOut]
    next_cursor: str | None


class ConversationDetailResponse(BaseModel):
    conversation: ConversationSummaryOut
    messages: list[MessageOut]
    actions: list[ActionOut]


def _summary(
    c: Conversation, last_message: tuple[str, datetime] | None
) -> ConversationSummaryOut:
    preview, preview_at = last_message if last_message is not None else (None, None)
    return ConversationSummaryOut(
        id=c.id,
        status=c.status.value,
        channel=c.channel,
        customer_ref=c.customer_ref,
        customer_label=c.customer_ref or "Unknown customer",
        last_message_preview=preview[:200] if preview else None,
        last_message_at=preview_at,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


async def _last_messages(
    session: AsyncSession, conversation_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, datetime]]:
    """One most-recent message per conversation, for the list view's
    preview text -- `DISTINCT ON` instead of an N+1 query per row."""
    if not conversation_ids:
        return {}
    query = (
        select(Message.conversation_id, Message.content, Message.created_at)
        .where(Message.conversation_id.in_(conversation_ids))
        .distinct(Message.conversation_id)
        .order_by(Message.conversation_id, Message.created_at.desc())
    )
    result = await session.execute(query)
    return {row.conversation_id: (row.content, row.created_at) for row in result.all()}


@router.get(
    "",
    response_model=ConversationListResponse,
    responses=error_responses(401, 403),
)
async def list_conversations(
    status_filter: str | None = Query(default=None, alias="status"),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=100),
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> ConversationListResponse:
    query = select(Conversation).order_by(Conversation.created_at.desc(), Conversation.id.desc())
    if status_filter:
        query = query.where(Conversation.status == status_filter)
    if cursor:
        try:
            cursor_created_at = datetime.fromisoformat(cursor)
        except ValueError as exc:
            raise AppError(400, "validation_error", "Invalid cursor") from exc
        query = query.where(Conversation.created_at < cursor_created_at)
    query = query.limit(limit + 1)

    result = await session.execute(query)
    rows = list(result.scalars().all())
    next_cursor = rows[limit].created_at.isoformat() if len(rows) > limit else None
    rows = rows[:limit]
    last_messages = await _last_messages(session, [c.id for c in rows])

    return ConversationListResponse(
        conversations=[_summary(c, last_messages.get(c.id)) for c in rows],
        next_cursor=next_cursor,
    )


@router.get(
    "/{conversation_id}",
    response_model=ConversationDetailResponse,
    responses=error_responses(401, 403, 404),
)
async def get_conversation(
    conversation_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> ConversationDetailResponse:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Conversation not found")

    messages_result = await session.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc())
    )
    actions_result = await session.execute(
        select(Action)
        .where(Action.conversation_id == conversation_id)
        .order_by(Action.created_at.asc())
    )

    last_messages = await _last_messages(session, [conversation_id])
    return ConversationDetailResponse(
        conversation=_summary(conversation, last_messages.get(conversation_id)),
        messages=[
            MessageOut(
                id=m.id,
                role=m.role,
                content=m.content,
                citations=m.citations or [],
                created_at=m.created_at,
                steps=m.steps or [],
            )
            for m in messages_result.scalars().all()
        ],
        actions=[
            ActionOut(
                id=a.id,
                tool_name=a.tool_name,
                args=a.args,
                verdict=a.verdict.value,
                reason=a.reason,
                result=a.result,
                executed_at=a.executed_at,
                created_at=a.created_at,
            )
            for a in actions_result.scalars().all()
        ],
    )
