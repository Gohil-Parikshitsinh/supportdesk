"""Phase 4 interfaces: the data models every protocol in this package
speaks. Binding names for Phase 5 -- see docs/CONTRACTS.md "Phase 4
interfaces" and the prompt this phase was built from
(prompts/phase-4-agent-core-prompt.md, "Interfaces to create").

All pydantic so they serialize directly as API response bodies / Redis
pub-sub payloads / structured log lines without a separate DTO layer.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------

ChatRole = Literal["system", "user", "assistant", "tool"]


class ChatMsg(BaseModel):
    role: ChatRole
    content: str
    tool_call_id: str | None = None


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class ToolCall(BaseModel):
    id: str
    name: str
    args: dict[str, Any]


class LLMUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class LLMResponse(BaseModel):
    text: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    parsed: dict[str, Any] | None = None
    usage: LLMUsage = Field(default_factory=LLMUsage)
    model: str


# ---------------------------------------------------------------------------
# Guardrails
# ---------------------------------------------------------------------------

GuardVerdict = Literal["allow", "refuse", "handoff"]


class PIIEntity(BaseModel):
    type: str
    start: int
    end: int


class GuardResult(BaseModel):
    masked_text: str
    pii_entities: list[PIIEntity] = Field(default_factory=list)
    injection_score: float = Field(ge=0, le=1)
    verdict: GuardVerdict
    reason: str | None = None


class GroundingResult(BaseModel):
    score: float = Field(ge=0, le=1)
    supported: bool
    unsupported_claims: list[str] = Field(default_factory=list)


class HandoffDecision(BaseModel):
    handoff: bool
    reason: str | None = None
    confidence: float = Field(ge=0, le=1)


# ---------------------------------------------------------------------------
# Agent models
# ---------------------------------------------------------------------------

PolicyVerdictValue = Literal["allow", "deny", "escalate"]


class PolicyVerdict(BaseModel):
    verdict: PolicyVerdictValue
    reason: str
    rule: str


class Citation(BaseModel):
    """Matches `app/schemas/retrieval.py::CitationOut` exactly (see
    docs/CONTRACTS.md "Phase 1: Retrieval" -> citation shape). Defined
    again here (not imported) because `app/contracts/` must not depend on
    `app/schemas/` -- Phase 5 is expected to depend on `app/contracts/`
    alone. `app/agent/integrations.py` converts between the two."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    label: str


class ActionRecord(BaseModel):
    tool_name: str
    args: dict[str, Any]
    verdict: PolicyVerdictValue
    reason: str
    result_summary: str | None = None
    executed: bool


AgentStep = Literal["guard", "route", "retrieve", "plan", "validate", "tool", "respond", "handoff"]
AgentStepStatus = Literal["started", "done", "failed"]


class AgentEvent(BaseModel):
    step: AgentStep
    status: AgentStepStatus
    detail: dict[str, Any] = Field(default_factory=dict)
    ts: datetime


class TurnResult(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    text: str
    citations: list[Citation] = Field(default_factory=list)
    actions: list[ActionRecord] = Field(default_factory=list)
    handed_off: bool = False
    handoff_reason: str | None = None
    confidence: float = Field(ge=0, le=1, default=1.0)
    grounding_score: float | None = None
    steps: list[AgentEvent] = Field(default_factory=list)
    trace_url: str | None = None
