"""`OpenAICompatibleLLM`: covers OpenAI, Groq, OpenRouter, Gemini's
OpenAI-compatible endpoint, and Ollama -- anything that speaks the OpenAI
chat-completions wire format, selected via `LLM_BASE_URL`.

Retries (429/5xx, up to 3 attempts total) and the 30s timeout are the
`openai` SDK's own built-in `max_retries`/`timeout` handling (exponential
backoff with jitter, same as every other OpenAI SDK retry) rather than a
hand-rolled loop -- one less untested code path for the one LLM client
this phase's tests never actually call live (`LLM_PROVIDER=fake`
everywhere; see docs/DECISIONS.md).
"""

import json
from typing import Any, cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from app.contracts.models import ChatMsg, LLMResponse, LLMUsage, ToolCall, ToolSpec

TIMEOUT_SECONDS = 30.0
# "up to 3 attempts total" -> 1 initial try + 2 retries; the openai SDK's
# `max_retries` counts retries only, not the initial attempt.
MAX_RETRIES = 2


def _to_openai_messages(messages: list[ChatMsg]) -> list[ChatCompletionMessageParam]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "tool":
            out.append(
                {"role": "tool", "content": m.content, "tool_call_id": m.tool_call_id or ""}
            )
        else:
            out.append({"role": m.role, "content": m.content})
    return cast(list[ChatCompletionMessageParam], out)


def _to_openai_tools(tools: list[ToolSpec] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.input_schema,
            },
        }
        for t in tools
    ]


class OpenAICompatibleLLM:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str | None = None,
    ) -> None:
        self._model = model
        self._client = AsyncOpenAI(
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
        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": _to_openai_messages(messages),
            "temperature": temperature,
        }
        openai_tools = _to_openai_tools(tools)
        if openai_tools is not None:
            kwargs["tools"] = openai_tools
        if response_schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "schema": response_schema, "strict": False},
            }

        completion = await self._client.chat.completions.create(**kwargs)
        choice = completion.choices[0]
        content = choice.message.content

        tool_calls = [
            ToolCall(
                id=tc.id,
                name=tc.function.name,
                args=json.loads(tc.function.arguments or "{}"),
            )
            for tc in (choice.message.tool_calls or [])
        ]

        parsed: dict[str, Any] | None = None
        if response_schema is not None and content:
            try:
                parsed = json.loads(content)
            except ValueError:
                parsed = None

        usage = completion.usage
        return LLMResponse(
            text=content,
            tool_calls=tool_calls,
            parsed=parsed,
            usage=LLMUsage(
                input_tokens=usage.prompt_tokens if usage else 0,
                output_tokens=usage.completion_tokens if usage else 0,
            ),
            model=completion.model or self._model,
        )
