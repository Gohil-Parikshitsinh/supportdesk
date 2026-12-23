"""`AnthropicLLM`: Claude via the Messages API.

Structured output has no first-class "response_format" in Anthropic's
API; when `response_schema` is given, this adds a synthetic tool
(`_SCHEMA_TOOL_NAME`) whose `input_schema` *is* `response_schema`, and
returns its `input` as `parsed`.

W4A-002 (real-LLM bug fix): earlier, this *forced* that synthetic tool
call (`tool_choice={"type": "tool", "name": ...}`) whenever
`response_schema` was given, silently dropping any real `tools` passed
alongside it -- so `app/agent/graph.py`'s `plan` node (which passes both,
since the fix for the "customer sees raw JSON" bug needs a structured
`{answer, confidence}` shape *and* the ability to call a business tool in
the same turn) could never actually reach a real tool through Anthropic.
Now: when real `tools` are also given, the schema tool is offered
*alongside* them with `tool_choice={"type": "auto"}` -- the model picks
either, matching `OpenAICompatibleLLM`'s `response_format` + `tools`
behavior (there too, a real tool call is never forced to also conform to
`response_schema`). Only when `response_schema` is the *only* thing on
offer (no real tools -- `route`/injection classifier/grounding judge,
which always want a structured answer and never offer tools) is the
schema tool still forced, so those callers keep a guaranteed-structured
response.

(Codex review finding on this same PR): a real, tenant-imported business
tool could legitimately be named `respond_with_schema` -- the exact
synthetic tool name -- in which case the response parser couldn't tell
the two apart and would misidentify a genuine business tool call as the
schema response, silently dropping it. `_unique_schema_tool_name()`
disambiguates (suffixes until there's no collision) before every call
that offers both, so the synthetic tool's name never collides with a
real one.

Retries (429/5xx) and the 30s timeout are the `anthropic` SDK's own
`max_retries`/`timeout`, exactly like `OpenAICompatibleLLM`.
"""

import itertools
from typing import Any

from anthropic import AsyncAnthropic

from app.contracts.models import ChatMsg, LLMResponse, LLMUsage, ToolCall, ToolSpec

TIMEOUT_SECONDS = 30.0
MAX_RETRIES = 2
DEFAULT_MAX_TOKENS = 1024
_SCHEMA_TOOL_NAME = "respond_with_schema"


def _unique_schema_tool_name(business_tools: list[dict[str, Any]]) -> str:
    """A real (tenant-imported) tool could legitimately be named
    `respond_with_schema` -- if it were offered under the exact same name
    as the synthetic schema tool, the response parser below couldn't tell
    the two apart (`block.name == _SCHEMA_TOOL_NAME` would misidentify a
    genuine business tool call as the schema response and silently drop
    it, never executing it). Disambiguates by suffixing until there's no
    collision, rather than ever risking that misidentification."""
    existing_names = {t["name"] for t in business_tools}
    if _SCHEMA_TOOL_NAME not in existing_names:
        return _SCHEMA_TOOL_NAME
    for suffix in itertools.count(1):
        candidate = f"{_SCHEMA_TOOL_NAME}__{suffix}"
        if candidate not in existing_names:
            return candidate
    raise AssertionError("unreachable")  # pragma: no cover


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

        schema_tool_name = _SCHEMA_TOOL_NAME
        if response_schema is not None:
            business_tools = _to_anthropic_tools(tools) or []
            schema_tool_name = _unique_schema_tool_name(business_tools)
            schema_tool = {
                "name": schema_tool_name,
                "description": "Respond with exactly this JSON shape when you are not "
                "calling one of the other tools below.",
                "input_schema": response_schema,
            }
            kwargs["tools"] = [*business_tools, schema_tool]
            if business_tools:
                # Real tools are also on offer this call -- let the model
                # choose either, rather than forcing the schema tool and
                # making the real ones unreachable (see module docstring).
                kwargs["tool_choice"] = {"type": "auto"}
            else:
                kwargs["tool_choice"] = {"type": "tool", "name": schema_tool_name}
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
                if block.name == schema_tool_name:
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
