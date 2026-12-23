"""The `Tracer` protocol and its Phase 4 default, `LogTracer`.

`tracer.trace(tenant_id, conversation_id, name)` is an async context
manager yielding a `TraceContext`, whose own `.span(...)` is itself an
async context manager (`TraceSpan`) -- so a node does:

```python
async with tracer.trace(tenant_id, conversation_id, "turn") as trace:
    async with trace.span("guard", input={"text_len": len(text)}) as span:
        result = await guardrails.guard_input(tenant_id, text)
        span.set_output({"verdict": result.verdict})
```

`TraceContext.url` is `None` for `LogTracer` (plain JSON logs have no
viewer URL); Phase 5's real tracer (e.g. Langfuse/LangSmith) is expected
to set a real one, surfaced to the frontend as `TurnResult.trace_url`.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Protocol

logger = logging.getLogger("supportdesk.trace")

MaskFn = Callable[[str], str]


def _mask_value(value: Any, mask: MaskFn) -> Any:
    """Recursively masks every string found in a span's input/output/
    metadata payload before it is ever logged -- "Never put unmasked PII
    into ... traces" is a hard guardrail, not best-effort."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, dict):
        return {k: _mask_value(v, mask) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_value(v, mask) for v in value]
    return value


class TraceSpan(Protocol):
    def set_output(self, output: Any) -> None: ...
    def set_metadata(self, metadata: dict[str, Any]) -> None: ...


class TraceContext(Protocol):
    url: str | None

    def span(
        self,
        name: str,
        *,
        input: Any = None,  # noqa: A002 -- matches the prompt's own parameter name
        output: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> Any: ...


class Tracer(Protocol):
    def trace(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, name: str
    ) -> Any: ...


class _LogSpan:
    def __init__(
        self,
        *,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        trace_name: str,
        name: str,
        input: Any,  # noqa: A002
        output: Any,
        metadata: dict[str, Any] | None,
        mask: MaskFn,
    ) -> None:
        self._tenant_id = tenant_id
        self._conversation_id = conversation_id
        self._trace_name = trace_name
        self._name = name
        self._input = input
        self._output = output
        self._metadata = metadata or {}
        self._mask = mask

    def set_output(self, output: Any) -> None:
        self._output = output

    def set_metadata(self, metadata: dict[str, Any]) -> None:
        self._metadata = {**self._metadata, **metadata}

    async def __aenter__(self) -> "_LogSpan":
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        status = "failed" if exc_type is not None else "done"
        if exc_type is not None:
            self._metadata = {**self._metadata, "error": str(exc)}
        logger.info(
            json.dumps(
                {
                    "trace": self._trace_name,
                    "span": self._name,
                    "status": status,
                    "tenant_id": str(self._tenant_id),
                    "conversation_id": str(self._conversation_id),
                    "input": _mask_value(self._input, self._mask),
                    "output": _mask_value(self._output, self._mask),
                    "metadata": _mask_value(self._metadata, self._mask),
                    "ts": datetime.now(UTC).isoformat(),
                }
            )
        )
        return False  # never swallow the node's own exception


class _LogTraceContext:
    url: str | None = None

    def __init__(
        self, *, tenant_id: uuid.UUID, conversation_id: uuid.UUID, name: str, mask: MaskFn
    ) -> None:
        self._tenant_id = tenant_id
        self._conversation_id = conversation_id
        self._name = name
        self._mask = mask

    def span(
        self,
        name: str,
        *,
        input: Any = None,  # noqa: A002
        output: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> _LogSpan:
        return _LogSpan(
            tenant_id=self._tenant_id,
            conversation_id=self._conversation_id,
            trace_name=self._name,
            name=name,
            input=input,
            output=output,
            metadata=metadata,
            mask=self._mask,
        )


class LogTracer:
    """Phase 4's default `Tracer`: structured JSON log lines (PII-masked
    via the configured `Guardrails.mask_for_logs`), no external viewer.
    `url` is always `None`."""

    def __init__(self, mask: MaskFn | None = None) -> None:
        self._mask = mask or (lambda text: text)

    @asynccontextmanager
    async def trace(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, name: str
    ) -> AsyncIterator[_LogTraceContext]:
        ctx = _LogTraceContext(
            tenant_id=tenant_id, conversation_id=conversation_id, name=name, mask=self._mask
        )
        logger.info(
            json.dumps(
                {
                    "trace": name,
                    "event": "trace.start",
                    "tenant_id": str(tenant_id),
                    "conversation_id": str(conversation_id),
                    "ts": datetime.now(UTC).isoformat(),
                }
            )
        )
        yield ctx
