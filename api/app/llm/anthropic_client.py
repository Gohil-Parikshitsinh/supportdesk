"""`AnthropicLLM`: Claude via the Messages API.

Structured output has no first-class "response_format" in Anthropic's
API; when `response_schema` is given, this forces a single synthetic
tool call (`tool_choice={"type": "tool", "name": "respond_with_schema"}`)
whose `input_schema` *is* `response_schema`, and returns its `input` as
`parsed`. Anthropic's API does not support forcing one tool while also
leaving others available for free choice in the same call, so
`response_schema` and `tools` are mutually exclusive on a single call --
the agent graph never needs both at once (see `app/agent/graph.py`:
`route` asks for structured output only; `plan` passes `tools` only).

Retries (429/5xx) and the 30s timeout are the `anthropic` SDK's own
`max_retries`/`timeout`, exactly like `OpenAICompatibleLLM`.
"""

from typing import Any

from anthropic import AsyncAnthropic

from app.contracts.models import ChatMsg, LLMResponse, LLMUsage, ToolCall, ToolSpec

TIMEOUT_SECONDS = 30.0
MAX_RETRIES = 2
DEFAULT_MAX_TOKENS = 1024
_SCHEMA_TOOL_NAME = "respond_with_schema"


def _split_system_and_turns(messages: list[ChatMsg]) -> tuple[str, list[dict[str, Any]]]:
    system_parts: list[str] = []
    turns: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            system_parts.append(m.content)
        elif m.role == "tool":
            turns.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": m.tool_call_id or "",
                            "content": m.content,
                        }
                    ],
                }
            )
        else:
            turns.append({"role": m.role, "content": m.content})
    return "\n\n".join(system_parts), turns


def _to_anthropic_tools(tools: list[ToolSpec] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    return [
        {"name": t.name, "description": t.description, "input_schema": t.input_schema}
        for t in tools
    ]


class AnthropicLLM:
    def __init__(self, *, api_key: str, model: str, base_url: str | None = None) -> None:
        self._model = model
        self._client = AsyncAnthropic(
            api_key=api_key or "unset",
            base_url=base_url,
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
        )

    async def complete(
        self,
        messages: list[ChatMsg],
        *,
        tools: list[ToolSpec] | None = None,
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        system, turns = _split_system_and_turns(messages)

        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": DEFAULT_MAX_TOKENS,
            "temperature": temperature,
            "messages": turns,
        }
        if system:
            kwargs["system"] = system

        if response_schema is not None:
            kwargs["tools"] = [
                {
                    "name": _SCHEMA_TOOL_NAME,
                    "description": "Respond with exactly this JSON shape.",
                    "input_schema": response_schema,
                }
            ]
            kwargs["tool_choice"] = {"type": "tool", "name": _SCHEMA_TOOL_NAME}
        elif tools:
            kwargs["tools"] = _to_anthropic_tools(tools)

        response = await self._client.messages.create(**kwargs)

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        parsed: dict[str, Any] | None = None
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                if block.name == _SCHEMA_TOOL_NAME:
                    parsed = dict(block.input)
                else:
                    tool_calls.append(
                        ToolCall(id=block.id, name=block.name, args=dict(block.input))
                    )

        return LLMResponse(
            text="\n".join(text_parts) or None,
            tool_calls=tool_calls,
            parsed=parsed,
            usage=LLMUsage(
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            ),
            model=response.model,
        )
