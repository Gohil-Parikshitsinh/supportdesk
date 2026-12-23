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
            schema_tool = {
                "name": _SCHEMA_TOOL_NAME,
                "description": "Respond with exactly this JSON shape when you are not "
                "calling one of the other tools below.",
                "input_schema": response_schema,
            }
            business_tools = _to_anthropic_tools(tools) or []
            kwargs["tools"] = [*business_tools, schema_tool]
            if business_tools:
                # Real tools are also on offer this call -- let the model
                # choose either, rather than forcing the schema tool and
                # making the real ones unreachable (see module docstring).
                kwargs["tool_choice"] = {"type": "auto"}
            else:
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
