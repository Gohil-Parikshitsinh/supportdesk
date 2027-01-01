"""The real `/v1/chat/ws` wire protocol, exactly as the prompt's step 7
specifies it -- supersedes both the never-wired-up Phase 0 placeholder
(`app/schemas/contracts.py::WSMessage`) and Phase 3's own guess at one
(`web/src/api/pending.ts`, pre-Phase-4). See docs/ARCHITECTURE.md
"Confirming the Phase 1-3 integration points".
"""

from typing import Any, Literal

from pydantic import BaseModel

from app.contracts.models import TurnResult


class WSUserMessage(BaseModel):
    type: Literal["user.message"] = "user.message"
    text: str
    client_msg_id: str


class WSAgentStep(BaseModel):
    type: Literal["agent.step"] = "agent.step"
    event: dict[str, Any]


class WSMessageDelta(BaseModel):
    type: Literal["message.delta"] = "message.delta"
    text: str


class WSMessageFinal(BaseModel):
    type: Literal["message.final"] = "message.final"
    result: TurnResult


class WSHandoffStarted(BaseModel):
    type: Literal["handoff.started"] = "handoff.started"
    reason: str


class WSHumanMessage(BaseModel):
    type: Literal["human.message"] = "human.message"
    text: str
    agent_name: str


class WSHandoffEnded(BaseModel):
    type: Literal["handoff.ended"] = "handoff.ended"


class WSErrorMessage(BaseModel):
    type: Literal["error"] = "error"
    code: str
    message: str


ServerWSMessage = (
    WSAgentStep
    | WSMessageDelta
    | WSMessageFinal
    | WSHandoffStarted
    | WSHumanMessage
    | WSHandoffEnded
    | WSErrorMessage
)
