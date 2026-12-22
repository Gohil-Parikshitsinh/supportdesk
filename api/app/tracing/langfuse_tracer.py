"""`LangfuseTracer`: the `Tracer` protocol backed by the Langfuse Python
SDK, one trace per turn (tagged `tenant_id`/`conversation_id`) and one
span per node -- falling back to `LogTracer`'s exact behavior, without
failing the request, whenever Langfuse isn't configured or isn't
reachable (`settings.langfuse_public_key`/`langfuse_secret_key` unset, or
a one-time `auth_check()` at construction fails/times out). See
docs/DECISIONS.md P5-006: this sandbox has neither a real key nor network
access to Langfuse Cloud, and no self-hosted instance is running (the
`tracing` profile in docker-compose.yml is opt-in) -- every test in this
phase exercises the fallback path, which is also the realistic path for
most CI/offline deploys, not a corner case.

The Langfuse SDK itself queues trace/span/generation calls locally and
flushes them to the server on a background thread (never a blocking
network call inline with `.trace()`/`.span()`) -- so even a genuinely
unreachable *already-connected* Langfuse host would not block or fail a
request after construction; the one-time `auth_check()` guard below
exists so `trace_url` is never populated with a URL that doesn't
actually resolve to anything.
"""

import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from app.contracts.tracer import LogTracer, TraceContext
from app.core.config import get_settings

logger = logging.getLogger("supportdesk.trace")

MaskFn = Callable[[str], str]

AUTH_CHECK_TIMEOUT_SECONDS = 3.0


def _mask_value(value: Any, mask: MaskFn) -> Any:
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, dict):
        return {k: _mask_value(v, mask) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_value(v, mask) for v in value]
    return value


class _LangfuseSpan:
    def __init__(self, span: Any, mask: MaskFn) -> None:
        self._span = span
        self._mask = mask
        self._output: Any = None
        self._metadata: dict[str, Any] = {}

    def set_output(self, output: Any) -> None:
        self._output = output

    def set_metadata(self, metadata: dict[str, Any]) -> None:
        self._metadata = {**self._metadata, **metadata}

    async def __aenter__(self) -> "_LangfuseSpan":
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        metadata = dict(self._metadata)
        if exc_type is not None:
            metadata["error"] = str(exc)
        try:
            self._span.end(
                output=_mask_value(self._output, self._mask),
                metadata=_mask_value(metadata, self._mask),
                level="ERROR" if exc_type is not None else "DEFAULT",
            )
        except Exception:  # noqa: BLE001 -- a trace-delivery problem must never fail the turn
            logger.warning("Langfuse: failed to end span", exc_info=True)
        return False


class _LangfuseTraceContext:
    def __init__(self, trace: Any, mask: MaskFn) -> None:
        self._trace = trace
        self._mask = mask
        try:
            self.url: str | None = trace.get_trace_url()
        except Exception:  # noqa: BLE001
            self.url = None

    def span(
        self,
        name: str,
        *,
        input: Any = None,  # noqa: A002
        output: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> _LangfuseSpan:
        span = self._trace.span(
            name=name,
            input=_mask_value(input, self._mask),
            metadata=_mask_value(metadata or {}, self._mask),
        )
        wrapped = _LangfuseSpan(span, self._mask)
        if output is not None:
            wrapped.set_output(output)
        return wrapped


class LangfuseTracer:
    def __init__(self, mask: MaskFn | None = None) -> None:
        self._mask = mask or (lambda text: text)
        self._fallback = LogTracer(mask=self._mask)
        self._client: Any = None

        settings = get_settings()
        if not (settings.langfuse_public_key and settings.langfuse_secret_key):
            logger.info("LangfuseTracer: no public/secret key configured -- using LogTracer.")
            return

        try:
            from langfuse import Langfuse

            client = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key,
                host=settings.langfuse_host,
                timeout=int(AUTH_CHECK_TIMEOUT_SECONDS),
            )
            if not client.auth_check():
                raise RuntimeError("Langfuse auth_check() returned False")
            self._client = client
            logger.info("LangfuseTracer: connected to %s", settings.langfuse_host)
        except Exception:  # noqa: BLE001 -- "fall back to LogTracer without failing the request"
            logger.warning(
                "LangfuseTracer: could not reach Langfuse at %s -- falling back to LogTracer. "
                "See docs/DECISIONS.md P5-006.",
                settings.langfuse_host,
                exc_info=True,
            )
            self._client = None

    @asynccontextmanager
    async def trace(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, name: str
    ) -> AsyncIterator[TraceContext]:
        if self._client is None:
            async with self._fallback.trace(tenant_id, conversation_id, name) as ctx:
                yield ctx
            return

        trace_obj = None
        try:
            trace_obj = self._client.trace(
                name=name,
                session_id=str(conversation_id),
                tags=[f"tenant:{tenant_id}"],
                metadata={"tenant_id": str(tenant_id), "conversation_id": str(conversation_id)},
            )
        except Exception:  # noqa: BLE001
            logger.warning(
                "Langfuse: failed to start a trace -- falling back for this turn.", exc_info=True
            )

        if trace_obj is None:
            async with self._fallback.trace(tenant_id, conversation_id, name) as ctx:
                yield ctx
            return

        langfuse_ctx: TraceContext = _LangfuseTraceContext(trace_obj, self._mask)
        yield langfuse_ctx
