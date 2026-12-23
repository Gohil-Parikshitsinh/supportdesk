"""`FakeLLM`: a deterministic, scripted `LLMClient` for tests and CI.
Never calls a real LLM -- see docs/DECISIONS.md and the "Guardrails &
Fallbacks" section of prompts/phase-4-agent-core-prompt.md ("Never call a
real LLM in tests or CI").

Scripted by an ordered list of `FakeLLMRule`s: the first rule whose
`pattern` matches the concatenation of every message's `content` (so a
test can key off either the user's text or a literal marker the agent
graph's own system prompts carry, e.g. `[[ROUTE]]`/`[[PLAN]]` -- see
`app/agent/graph.py`) wins; `default_rule` is used if none match. Every
call is recorded in `.calls` for assertions.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from app.contracts.models import ChatMsg, LLMResponse, LLMUsage, ToolCall, ToolSpec


@dataclass
class FakeLLMRule:
    pattern: re.Pattern[str]
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    parsed: dict[str, Any] | None = None


@dataclass
class FakeLLMCall:
    messages: list[ChatMsg]
    tools: list[ToolSpec] | None
    response_schema: dict[str, Any] | None
    temperature: float


_DEFAULT_RULE = FakeLLMRule(
    pattern=re.compile(r".*", re.DOTALL),
    text="I'm not sure about that yet -- let me connect you with a teammate.",
    parsed={"intent": "question", "confidence": 0.4},
)


class FakeLLM:
    def __init__(
        self,
        rules: list[FakeLLMRule] | None = None,
        *,
        default_rule: FakeLLMRule | None = None,
        model: str = "fake-llm",
    ) -> None:
        self.rules = rules or []
        self.default_rule = default_rule or _DEFAULT_RULE
        self.model = model
        self.calls: list[FakeLLMCall] = []

    def add_rule(self, rule: FakeLLMRule) -> None:
        self.rules.append(rule)

    async def complete(
        self,
        messages: list[ChatMsg],
        *,
        tools: list[ToolSpec] | None = None,
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        self.calls.append(
            FakeLLMCall(
                messages=list(messages),
                tools=tools,
                response_schema=response_schema,
                temperature=temperature,
            )
        )
        haystack = "\n".join(m.content for m in messages)
        rule = next((r for r in self.rules if r.pattern.search(haystack)), self.default_rule)

        input_tokens = sum(len(m.content.split()) for m in messages)
        output_tokens = len((rule.text or "").split()) + len(rule.tool_calls) * 5

        return LLMResponse(
            text=rule.text,
            tool_calls=list(rule.tool_calls),
            parsed=rule.parsed,
            usage=LLMUsage(input_tokens=input_tokens, output_tokens=output_tokens),
            model=self.model,
        )
