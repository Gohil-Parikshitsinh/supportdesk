"""`ProductionHandoffService`: Phase 5's `HandoffService` protocol
implementation (`escalate`/`is_bot_paused`, same as Phase 4's
`DbHandoffService`), plus the claim/reply/resolve/list surface the
Phase 5 REST/WS routers (`app/routers/handoffs.py`) call directly --
those four are *not* part of the frozen `HandoffService` protocol (which
only ever needed `escalate`/`is_bot_paused` for the agent graph), so
their shape is this phase's own to design, within the endpoint contract
the prompt fixes.

Every method opens and commits its own short transaction (same pattern as
Phase 4's `DbHandoffService` -- see its own docstring for why: a handoff
is its own service boundary, and none of these methods receive a
session).
"""

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.ws_messages import WSHandoffEnded, WSHandoffStarted, WSHumanMessage
from app.contracts.handoff import redis_channel_for
from app.core.redis import get_redis
from app.db.session import get_session_factory, set_tenant_context
from app.models.audit_log import AuditLog
from app.models.conversation import Conversation, ConversationStatus
from app.models.handoff import Handoff, HandoffStatus
from app.models.message import Message
from app.services.webhooks.service import emit_event

SessionFactory = Callable[[], AsyncSession] | async_sessionmaker[AsyncSession]

# Redis pub/sub channel the admin WS (`WS /v1/handoffs/ws`) relays from --
# one channel per tenant so one tenant's admin inbox never sees another
# tenant's handoff events (the WS handler subscribes using the connecting
# admin key's own tenant_id, never a client-supplied one).
HANDOFFS_CHANNEL_PREFIX = "handoffs"


def handoffs_channel_for(tenant_id: uuid.UUID) -> str:
    return f"{HANDOFFS_CHANNEL_PREFIX}:{tenant_id}"


class HandoffNotFoundError(Exception):
    pass


class HandoffConflictError(Exception):
    """Raised with `.assigned_to` set when a claim/reply/resolve can't
    proceed because of the handoff's current status/assignment -- the
    router maps this to 409."""

    def __init__(self, message: str, *, assigned_to: str | None = None) -> None:
        super().__init__(message)
        self.assigned_to = assigned_to


def _handoff_dict(
    handoff: Handoff, *, customer_ref: str | None, last_message_preview: str | None
) -> dict[str, Any]:
    return {
        "id": str(handoff.id),
        "conversation_id": str(handoff.conversation_id),
        "reason": handoff.reason,
        "confidence": float(handoff.confidence) if handoff.confidence is not None else None,
        "summary": handoff.summary,
        "status": handoff.status.value,
        "assigned_to": handoff.assigned_to,
        "created_at": handoff.created_at.isoformat(),
        "claimed_at": handoff.claimed_at.isoformat() if handoff.claimed_at else None,
        "resolved_at": handoff.resolved_at.isoformat() if handoff.resolved_at else None,
        "customer_ref": customer_ref,
        "last_message_preview": last_message_preview[:200] if last_message_preview else None,
    }


class ProductionHandoffService:
    def __init__(self, session_factory: SessionFactory | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    # --- HandoffService protocol (called from app/agent/graph.py) -----

    async def escalate(
        self,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        reason: str,
        confidence: float,
        summary: str,
    ) -> uuid.UUID:
        async with self._session_factory() as session:
            await set_tenant_context(session, tenant_id)

            handoff = Handoff(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                reason=reason,
                summary=summary,
                confidence=confidence,
                status=HandoffStatus.open,
            )
            session.add(handoff)

            conversation = await session.get(Conversation, conversation_id)
            if conversation is not None:
                conversation.status = ConversationStatus.handoff
            await session.flush()

            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor="system",
                    action="handoff.created",
                    target=str(handoff.id),
                    diff={"reason": reason, "confidence": confidence},
                )
            )

            await emit_event(
                session,
                tenant_id=tenant_id,
                event="conversation.escalated",
                data={
                    "conversation_id": str(conversation_id),
                    "handoff_id": str(handoff.id),
                    "reason": reason,
                    "confidence": confidence,
                },
            )
            await session.commit()

            redis = get_redis()
            await redis.publish(
                redis_channel_for(conversation_id),
                json.dumps(WSHandoffStarted(reason=reason).model_dump()),
            )
            await redis.publish(
                handoffs_channel_for(tenant_id),
                json.dumps(
                    {
                        "type": "handoff.created",
                        "handoff": _handoff_dict(
                            handoff,
                            customer_ref=conversation.customer_ref if conversation else None,
                            last_message_preview=None,
                        ),
                    }
                ),
            )

            return handoff.id

    async def is_bot_paused(self, tenant_id: uuid.UUID, conversation_id: uuid.UUID) -> bool:
        async with self._session_factory() as session:
            await set_tenant_context(session, tenant_id)
            result = await session.execute(
                select(Conversation.status).where(Conversation.id == conversation_id)
            )
            status = result.scalar_one_or_none()
            return status == ConversationStatus.handoff

    # --- router-facing surface (not part of the frozen protocol) -------

    async def _get(self, session: AsyncSession, handoff_id: uuid.UUID) -> Handoff:
        handoff = await session.get(Handoff, handoff_id)
        if handoff is None:
            raise HandoffNotFoundError(str(handoff_id))
        return handoff

    async def _last_message_preview(
        self, session: AsyncSession, conversation_id: uuid.UUID
    ) -> str | None:
        result = await session.execute(
            select(Message.content)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_handoffs(
        self,
        tenant_id: uuid.UUID,
        *,
        status: HandoffStatus | None,
        cursor: datetime | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], datetime | None]:
        async with self._session_factory() as session:
            await set_tenant_context(session, tenant_id)
            query = select(Handoff).order_by(Handoff.created_at.desc(), Handoff.id.desc())
            if status is not None:
                query = query.where(Handoff.status == status)
            if cursor is not None:
                query = query.where(Handoff.created_at < cursor)
            query = query.limit(limit + 1)

            rows = list((await session.execute(query)).scalars().all())
            next_cursor = rows[limit].created_at if len(rows) > limit else None
            rows = rows[:limit]

            conversation_ids = [h.conversation_id for h in rows]
            conversations: dict[uuid.UUID, Conversation] = {}
            if conversation_ids:
                conv_result = await session.execute(
                    select(Conversation).where(Conversation.id.in_(conversation_ids))
                )
                conversations = {c.id: c for c in conv_result.scalars().all()}

            items = []
            for h in rows:
                preview = await self._last_message_preview(session, h.conversation_id)
                conversation = conversations.get(h.conversation_id)
                items.append(
                    _handoff_dict(
                        h,
                        customer_ref=conversation.customer_ref if conversation else None,
                        last_message_preview=preview,
                    )
                )
            return items, next_cursor

    async def claim(
        self, tenant_id: uuid.UUID, handoff_id: uuid.UUID, agent_name: str
    ) -> dict[str, Any]:
        async with self._session_factory() as session:
            await set_tenant_context(session, tenant_id)
            handoff = await self._get(session, handoff_id)

            if handoff.status == HandoffStatus.claimed:
                if handoff.assigned_to == agent_name:
                    conversation = await session.get(Conversation, handoff.conversation_id)
                    preview = await self._last_message_preview(session, handoff.conversation_id)
                    return _handoff_dict(
                        handoff,
                        customer_ref=conversation.customer_ref if conversation else None,
                        last_message_preview=preview,
                    )
                raise HandoffConflictError(
                    "Handoff is already claimed by another agent.", assigned_to=handoff.assigned_to
                )
            if handoff.status == HandoffStatus.resolved:
                raise HandoffConflictError("Handoff is already resolved.")

            handoff.status = HandoffStatus.claimed
            handoff.assigned_to = agent_name
            handoff.claimed_at = datetime.now(UTC)
            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor=agent_name,
                    action="handoff.claimed",
                    target=str(handoff.id),
                    diff={"status": handoff.status.value},
                )
            )
            await session.flush()

            conversation = await session.get(Conversation, handoff.conversation_id)
            preview = await self._last_message_preview(session, handoff.conversation_id)
            body = _handoff_dict(
                handoff,
                customer_ref=conversation.customer_ref if conversation else None,
                last_message_preview=preview,
            )
            await session.commit()

            await get_redis().publish(
                handoffs_channel_for(tenant_id),
                json.dumps({"type": "handoff.updated", "handoff": body}),
            )
            return body

    async def reply(
        self, tenant_id: uuid.UUID, handoff_id: uuid.UUID, content: str
    ) -> dict[str, Any]:
        """The contract's `POST /v1/handoffs/{id}/reply` request body is
        `{content}` alone -- no caller-supplied agent identity -- so
        "only the claimer" is enforced as "only while the handoff is
        actually in `claimed` status" (you must claim it first); the
        reply is then attributed to whichever agent name the `claim` call
        recorded (`handoff.assigned_to`), the only agent identity this
        contract gives us. See docs/DECISIONS.md P5-005.
        """
        async with self._session_factory() as session:
            await set_tenant_context(session, tenant_id)
            handoff = await self._get(session, handoff_id)

            if handoff.status != HandoffStatus.claimed:
                raise HandoffConflictError("Handoff is not currently claimed -- claim it first.")
            agent_name = handoff.assigned_to or "unknown"

            message = Message(
                tenant_id=tenant_id,
                conversation_id=handoff.conversation_id,
                role="human_agent",
                content=content,
                masked=False,
            )
            session.add(message)
            await session.flush()  # populates message.id for the audit diff below
            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor=agent_name,
                    action="handoff.reply",
                    target=str(handoff.id),
                    diff={"message_id": str(message.id)},
                )
            )
            await session.commit()

            message_body = {
                "id": str(message.id),
                "conversation_id": str(handoff.conversation_id),
                "role": message.role,
                "content": message.content,
                "created_at": message.created_at.isoformat(),
            }

            redis = get_redis()
            await redis.publish(
                redis_channel_for(handoff.conversation_id),
                json.dumps(WSHumanMessage(text=content, agent_name=agent_name).model_dump()),
            )
            await redis.publish(
                handoffs_channel_for(tenant_id),
                json.dumps(
                    {
                        "type": "conversation.message",
                        "conversation_id": str(handoff.conversation_id),
                        "message": message_body,
                    }
                ),
            )
            return message_body

    async def resolve(
        self, tenant_id: uuid.UUID, handoff_id: uuid.UUID, *, hand_back_to_bot: bool
    ) -> dict[str, Any]:
        async with self._session_factory() as session:
            await set_tenant_context(session, tenant_id)
            handoff = await self._get(session, handoff_id)

            if handoff.status == HandoffStatus.resolved:
                raise HandoffConflictError("Handoff is already resolved.")

            handoff.status = HandoffStatus.resolved
            handoff.resolved_at = datetime.now(UTC)

            conversation = await session.get(Conversation, handoff.conversation_id)
            if conversation is not None:
                conversation.status = (
                    ConversationStatus.bot if hand_back_to_bot else ConversationStatus.closed
                )

            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor=handoff.assigned_to or "system",
                    action="handoff.resolved",
                    target=str(handoff.id),
                    diff={"hand_back_to_bot": hand_back_to_bot},
                )
            )
            await session.flush()

            preview = await self._last_message_preview(session, handoff.conversation_id)
            body = _handoff_dict(
                handoff,
                customer_ref=conversation.customer_ref if conversation else None,
                last_message_preview=preview,
            )
            await session.commit()

            redis = get_redis()
            if hand_back_to_bot:
                await redis.publish(
                    redis_channel_for(handoff.conversation_id),
                    json.dumps(WSHandoffEnded().model_dump()),
                )
            await redis.publish(
                handoffs_channel_for(tenant_id),
                json.dumps({"type": "handoff.updated", "handoff": body}),
            )
            return body
