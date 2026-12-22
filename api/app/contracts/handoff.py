"""The `HandoffService` protocol and its Phase 4 default,
`DbHandoffService`.

Neither protocol method takes a `session` (unlike the Phase 1/2
functions this phase calls -- see docs/DECISIONS.md P4-001): a handoff
is its own service boundary, so `DbHandoffService` opens and commits its
own short transaction per call rather than sharing the caller's. Phase 5
is expected to replace this with a richer handoff/claim/reply workflow
behind the same two methods.
"""

import json
import uuid
from collections.abc import Callable
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.redis import get_redis
from app.db.session import get_session_factory, set_tenant_context
from app.models.conversation import Conversation, ConversationStatus
from app.models.handoff import Handoff
from app.services.webhooks.service import emit_event

SessionFactory = Callable[[], AsyncSession] | async_sessionmaker[AsyncSession]


def redis_channel_for(conversation_id: uuid.UUID) -> str:
    """The Redis pub/sub channel `WS /v1/chat/ws` relays from -- a human
    agent reply or a Phase-5 handoff-ended event published here reaches
    every open WebSocket connection for this conversation. See
    docs/CONTRACTS.md "Phase 4: chat WebSocket"."""
    return f"conv:{conversation_id}"


class HandoffService(Protocol):
    async def escalate(
        self,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        reason: str,
        confidence: float,
        summary: str,
    ) -> uuid.UUID: ...

    async def is_bot_paused(self, tenant_id: uuid.UUID, conversation_id: uuid.UUID) -> bool: ...


class DbHandoffService:
    def __init__(self, session_factory: SessionFactory | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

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
                reason=summary,
                confidence=confidence,
            )
            session.add(handoff)

            conversation = await session.get(Conversation, conversation_id)
            if conversation is not None:
                conversation.status = ConversationStatus.handoff
            await session.flush()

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
                json.dumps({"type": "handoff.started", "reason": reason}),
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
