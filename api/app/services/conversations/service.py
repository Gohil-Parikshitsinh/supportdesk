"""`run_turn`: the one entry point both `POST /v1/chat/messages` and the
`/v1/chat/ws` handler call. Creates/continues a conversation, applies the
"same client_msg_id never repeats a tool call" idempotency guarantee,
runs the agent graph (unless the conversation is paused for a human),
and persists everything (messages, actions, usage_events) under RLS.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.checkpointer import checkpointer_for_turn
from app.agent.graph import AgentDeps, AgentState, build_graph
from app.agent.integrations import get_active_config
from app.contracts.models import ActionRecord, AgentEvent, Citation, TurnResult
from app.contracts.registry import get_guardrails, get_handoff_service, get_llm, get_tracer
from app.db.session import set_tenant_context
from app.models.action import Action, ActionVerdict
from app.models.conversation import Conversation, ConversationStatus
from app.models.message import Message
from app.models.usage_event import UsageEvent


class ConversationNotFoundError(Exception):
    pass


async def _get_or_create_conversation(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    customer_ref: str | None,
) -> Conversation:
    if conversation_id is None:
        new_conversation = Conversation(
            tenant_id=tenant_id, channel="widget", customer_ref=customer_ref
        )
        session.add(new_conversation)
        await session.flush()
        return new_conversation

    existing: Conversation | None = await session.get(Conversation, conversation_id)
    if existing is None:
        # RLS means this is indistinguishable from "belongs to another
        # tenant" -- both are reported identically to the caller (never
        # leak whether a conversation id exists for someone else).
        raise ConversationNotFoundError(str(conversation_id))
    owner_mismatch = (
        existing.customer_ref is not None
        and customer_ref is not None
        and existing.customer_ref != customer_ref
    )
    if owner_mismatch:
        # A widget key is shared tenant-wide, not per-customer -- RLS
        # alone can't stop one customer from passing another's
        # conversation_id within the *same* tenant. Treat a customer_ref
        # mismatch exactly like "not found", same as the cross-tenant
        # case above.
        raise ConversationNotFoundError(str(conversation_id))
    if customer_ref is not None and existing.customer_ref is None:
        existing.customer_ref = customer_ref
    return existing


async def _find_existing_reply(
    session: AsyncSession, conversation_id: uuid.UUID, client_msg_id: str
) -> Message | None:
    result = await session.execute(
        select(Message).where(
            Message.conversation_id == conversation_id,
            Message.client_msg_id == client_msg_id,
            Message.role == "assistant",
        )
    )
    return result.scalar_one_or_none()


async def _reconstruct_turn_result(
    session: AsyncSession, conversation_id: uuid.UUID, client_msg_id: str, reply: Message
) -> TurnResult:
    result = await session.execute(
        select(Action).where(
            Action.conversation_id == conversation_id, Action.client_msg_id == client_msg_id
        )
    )
    actions = [
        ActionRecord(
            tool_name=a.tool_name,
            args=a.args,
            verdict=a.verdict.value,
            reason=a.reason or "",
            result_summary=(a.result or {}).get("summary") if a.result else None,
            executed=a.executed_at is not None,
        )
        for a in result.scalars().all()
    ]
    return TurnResult(
        conversation_id=conversation_id,
        message_id=reply.id,
        text=reply.content,
        citations=[Citation(**c) for c in (reply.citations or [])],
        actions=actions,
        handed_off=reply.handed_off,
        handoff_reason=reply.handoff_reason,
        confidence=float(reply.confidence) if reply.confidence is not None else 1.0,
        grounding_score=float(reply.grounding_score) if reply.grounding_score is not None else None,
        steps=[AgentEvent(**s) for s in (reply.steps or [])],
        trace_url=None,
    )


def _paused_turn_result(conversation_id: uuid.UUID, message_id: uuid.UUID) -> TurnResult:
    return TurnResult(
        conversation_id=conversation_id,
        message_id=message_id,
        text="",
        citations=[],
        actions=[],
        handed_off=True,
        handoff_reason="A human teammate is already handling this conversation.",
        confidence=0.0,
        grounding_score=None,
        steps=[],
        trace_url=None,
    )


async def run_turn(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    tenant_slug: str,
    conversation_id: uuid.UUID | None,
    text: str,
    customer_ref: str | None,
    client_msg_id: str,
    identity_verified: bool = False,
) -> TurnResult:
    conversation = await _get_or_create_conversation(
        session, tenant_id=tenant_id, conversation_id=conversation_id, customer_ref=customer_ref
    )

    existing_reply = await _find_existing_reply(session, conversation.id, client_msg_id)
    if existing_reply is not None:
        return await _reconstruct_turn_result(
            session, conversation.id, client_msg_id, existing_reply
        )

    guardrails = get_guardrails()
    guard_result = await guardrails.guard_input(tenant_id, text)

    user_message = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        role="user",
        content=guard_result.masked_text,
        masked=True,
        client_msg_id=client_msg_id,
    )
    session.add(user_message)
    # Commits (not just flushes) the conversation + user message now,
    # *before* the graph runs -- `HandoffService.escalate()` (called from
    # inside the graph's `handoff` node) opens its own separate session,
    # and a row only `flush()`-ed in this one isn't visible to it yet (a
    # foreign-key reference to an uncommitted conversation_id would
    # simply fail). Also the right behavior on its own merits: the
    # customer's message is durably stored even if the agent then fails.
    await session.commit()
    # SET LOCAL app.tenant_id is transaction-scoped (see
    # app/db/session.py::set_tenant_context's own docstring) -- commit()
    # just ended that transaction, so RLS would silently filter every
    # later query on this session to zero rows unless re-applied here.
    await set_tenant_context(session, tenant_id)

    handoff_service = get_handoff_service()
    if await handoff_service.is_bot_paused(tenant_id, conversation.id):
        return _paused_turn_result(conversation.id, user_message.id)

    active_config = await get_active_config(session, tenant_id)
    config_dict: dict[str, Any] = active_config.parsed if active_config is not None else {}

    tracer = get_tracer()
    llm = get_llm()

    async with (
        tracer.trace(tenant_id, conversation.id, "chat_turn") as trace_ctx,
        checkpointer_for_turn() as checkpointer,
    ):
        deps = AgentDeps(
            session=session,
            tenant_id=tenant_id,
            tenant_slug=tenant_slug,
            llm=llm,
            guardrails=guardrails,
            handoff_service=handoff_service,
            trace_ctx=trace_ctx,
        )
        graph = build_graph(deps, checkpointer)
        input_state: AgentState = {
            "tenant_id": str(tenant_id),
            "tenant_slug": tenant_slug,
            "conversation_id": str(conversation.id),
            "customer_ref": conversation.customer_ref,
            "identity_verified": identity_verified,
            "client_msg_id": client_msg_id,
            "raw_text": text,
            "config": config_dict,
        }
        final_state = await graph.ainvoke(
            input_state, config={"configurable": {"thread_id": str(conversation.id)}}
        )
        trace_url = trace_ctx.url

    text_out = final_state.get("answer_text") or (
        "A member of our team will follow up with you shortly."
    )
    citations = [Citation(**c) for c in final_state.get("citations", [])]
    steps = [AgentEvent(**s) for s in final_state.get("steps", [])]
    handed_off = bool(final_state.get("handed_off"))
    handoff_reason = final_state.get("handoff_reason")
    confidence = float(final_state.get("confidence", 1.0))
    grounding_score = final_state.get("grounding_score")

    assistant_message = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        role="assistant",
        content=text_out,
        citations=[c.model_dump(mode="json") for c in citations],
        masked=True,
        client_msg_id=client_msg_id,
        steps=[s.model_dump(mode="json") for s in steps],
        confidence=confidence,
        grounding_score=grounding_score,
        handed_off=handed_off,
        handoff_reason=handoff_reason,
    )
    session.add(assistant_message)

    action_records: list[ActionRecord] = []
    for raw_action in final_state.get("actions", []):
        executed = bool(raw_action.get("executed"))
        result_summary = raw_action.get("result_summary")
        session.add(
            Action(
                tenant_id=tenant_id,
                conversation_id=conversation.id,
                tool_name=raw_action["tool_name"],
                args=raw_action["args"],
                verdict=ActionVerdict(raw_action["verdict"]),
                reason=raw_action.get("reason"),
                result={"summary": result_summary} if result_summary else None,
                executed_at=datetime.now(UTC) if executed else None,
                idempotency_key=raw_action.get("idempotency_key"),
                client_msg_id=client_msg_id,
            )
        )
        action_records.append(
            ActionRecord(
                tool_name=raw_action["tool_name"],
                args=raw_action["args"],
                verdict=raw_action["verdict"],
                reason=raw_action.get("reason", ""),
                result_summary=raw_action.get("result_summary"),
                executed=executed,
            )
        )

    input_tokens = final_state.get("usage_input_tokens", 0)
    output_tokens = final_state.get("usage_output_tokens", 0)
    tool_calls = final_state.get("tool_call_count", 0)
    if input_tokens:
        session.add(
            UsageEvent(
                tenant_id=tenant_id, conversation_id=conversation.id,
                kind="llm_input_tokens", quantity=input_tokens,
            )
        )
    if output_tokens:
        session.add(
            UsageEvent(
                tenant_id=tenant_id, conversation_id=conversation.id,
                kind="llm_output_tokens", quantity=output_tokens,
            )
        )
    if tool_calls:
        session.add(
            UsageEvent(
                tenant_id=tenant_id, conversation_id=conversation.id,
                kind="tool_call", quantity=tool_calls,
            )
        )

    if handed_off and conversation.status != ConversationStatus.handoff:
        # The agent graph's own `handoff` node already called
        # `HandoffService.escalate(...)` (its own short transaction, per
        # docs/DECISIONS.md) -- it updates `conversations.status` itself,
        # so this is a defensive no-op in the common case, not a second
        # write. Kept for the rare "guard refused" / node-failure paths
        # that set handed_off without ever reaching the handoff node (not
        # possible today, since every one of those routes *does* go
        # through handoff -- but cheap insurance against a future change
        # to that routing).
        conversation.status = ConversationStatus.handoff

    await session.flush()
    await session.commit()

    return TurnResult(
        conversation_id=conversation.id,
        message_id=assistant_message.id,
        text=text_out,
        citations=citations,
        actions=action_records,
        handed_off=handed_off,
        handoff_reason=handoff_reason,
        confidence=confidence,
        grounding_score=grounding_score,
        steps=steps,
        trace_url=trace_url,
    )
