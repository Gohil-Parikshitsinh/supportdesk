"""Cross-service message contracts, defined but NOT wired up in Phase 0.

These models fix the shape of messages that will cross a process boundary
in later phases: the WebSocket chat channel, Celery task payloads, and
outbound webhook event bodies. No code in this phase sends, receives, or
validates these -- they exist so that phase boundaries agree on a schema
ahead of time. See docs/CONTRACTS.md for the human-readable version of
this file.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

# --------------------------------------------------------------------------
# WebSocket chat messages (customer <-> agent, later phase)
# --------------------------------------------------------------------------


class WSClientMessage(BaseModel):
    """Sent by a widget/client over the chat WebSocket."""

    type: Literal["message"] = "message"
    conversation_id: uuid.UUID
    content: str


class WSAgentToken(BaseModel):
    """One streamed token of the agent's reply."""

    type: Literal["token"] = "token"
    conversation_id: uuid.UUID
    token: str


class WSAgentMessage(BaseModel):
    """A complete agent reply, with citations into `chunks`."""

    type: Literal["agent_message"] = "agent_message"
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    content: str
    citations: list["WSCitation"] = []


class WSCitation(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    section: str | None = None
    page: int | None = None


class WSHandoff(BaseModel):
    """Sent when the agent hands the conversation to a human."""

    type: Literal["handoff"] = "handoff"
    conversation_id: uuid.UUID
    reason: str
    confidence: float


class WSError(BaseModel):
    type: Literal["error"] = "error"
    conversation_id: uuid.UUID
    code: str
    message: str


WSMessage = WSClientMessage | WSAgentToken | WSAgentMessage | WSHandoff | WSError


# --------------------------------------------------------------------------
# Celery task payloads
# --------------------------------------------------------------------------


class IngestDocumentPayload(BaseModel):
    """Payload for the (future) `ingest_document` task: chunk a document,
    embed each chunk, and mark it ready/failed. Every task payload in this
    system carries tenant_id so with_tenant_context (worker/app/tenant_context.py)
    can set RLS context before any query runs."""

    tenant_id: uuid.UUID
    document_id: uuid.UUID
    storage_path: str
    mime_type: str


class DeliverWebhookPayload(BaseModel):
    """Payload for the (future) `deliver_webhook` task: POST one event to
    one tenant-configured endpoint, with retry/backoff tracked in
    webhook_deliveries."""

    tenant_id: uuid.UUID
    delivery_id: uuid.UUID
    endpoint_id: uuid.UUID
    event: str
    payload: dict[str, Any]
    attempt: int = 1


# --------------------------------------------------------------------------
# Webhook event bodies (what deliver_webhook POSTs to a tenant's endpoint)
# --------------------------------------------------------------------------


class WebhookEventEnvelope(BaseModel):
    """Common envelope for every webhook event body. `data` holds one of
    the event-specific payloads below, matching `event`."""

    event: Literal[
        "conversation.escalated", "action.executed", "conversation.closed"
    ]
    occurred_at: datetime
    tenant_id: uuid.UUID
    data: dict[str, Any]


class ConversationEscalatedEvent(BaseModel):
    conversation_id: uuid.UUID
    handoff_id: uuid.UUID
    reason: str
    confidence: float


class ActionExecutedEvent(BaseModel):
    action_id: uuid.UUID
    conversation_id: uuid.UUID
    tool_name: str
    verdict: Literal["allow", "deny", "escalate"]
    result: dict[str, Any] | None = None


class ConversationClosedEvent(BaseModel):
    conversation_id: uuid.UUID
    closed_reason: str | None = None
