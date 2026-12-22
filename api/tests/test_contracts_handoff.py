import uuid

import httpx

from app.contracts.handoff import DbHandoffService, redis_channel_for
from app.db.session import get_session_factory, set_tenant_context
from app.models.conversation import Conversation, ConversationStatus


async def _make_conversation(tenant_id: uuid.UUID) -> uuid.UUID:
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        conversation = Conversation(
            tenant_id=tenant_id, channel="widget", customer_ref="+91-90000-00001"
        )
        session.add(conversation)
        await session.commit()
        return conversation.id


async def test_is_bot_paused_false_for_a_fresh_conversation(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(tenant_id)

    service = DbHandoffService()
    assert await service.is_bot_paused(tenant_id, conversation_id) is False


async def test_escalate_creates_handoff_row_and_pauses_the_bot(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(tenant_id)

    service = DbHandoffService()
    handoff_id = await service.escalate(
        tenant_id,
        conversation_id,
        "Customer asked for a human.",
        0.3,
        "Customer wants a refund escalated.",
    )
    assert isinstance(handoff_id, uuid.UUID)

    assert await service.is_bot_paused(tenant_id, conversation_id) is True

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.status == ConversationStatus.handoff


async def test_escalate_publishes_to_the_conversation_redis_channel(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    from app.core.redis import get_redis

    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    conversation_id = await _make_conversation(tenant_id)

    redis = get_redis()
    pubsub = redis.pubsub()
    await pubsub.subscribe(redis_channel_for(conversation_id))

    service = DbHandoffService()
    await service.escalate(tenant_id, conversation_id, "reason", 0.1, "summary")

    message = None
    for _ in range(10):
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
        if message is not None:
            break
    assert message is not None
    assert "handoff.started" in message["data"]
    await pubsub.unsubscribe()
    await pubsub.aclose()
