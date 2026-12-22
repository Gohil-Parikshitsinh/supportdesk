"""The `LLMClient` protocol. The LLM only proposes; nothing in this
protocol lets an implementation execute a tool or decide a policy
outcome -- it returns a `ToolCall` *proposal*, same as any other field on
`LLMResponse`. See `app/contracts/testing.py::FakeLLM` (tests) and
`app/llm/` (real implementations).
"""

from typing import Any, Protocol

from app.contracts.models import ChatMsg, LLMResponse, ToolSpec


class LLMClient(Protocol):
    async def complete(
        self,
        messages: list[ChatMsg],
        *,
        tools: list[ToolSpec] | None = None,
        response_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse: ...
