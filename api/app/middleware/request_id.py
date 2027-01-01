"""Request IDs in logs and responses (Phase 7 hardening -- see
docs/DEPLOY.md / docs/RUNBOOK.md's "correlate a user-reported error" entry).

A request either arrives with its own `X-Request-ID` (Caddy forwards
whatever the client sent; a future edge layer could also mint one) or
gets a fresh UUID4 here. Either way it's echoed back on the response and
exposed to every log line for the duration of the request via a
`contextvars.ContextVar` + `logging.Filter`, so an operator can grep one
ID across access logs, app logs and a user's bug report.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

REQUEST_ID_HEADER = "X-Request-ID"

_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


def get_request_id() -> str:
    """Current request's ID, or "-" outside a request (e.g. a worker task)."""
    return _request_id_ctx.get()


class RequestIDLogFilter(logging.Filter):
    """Attach `%(request_id)s` to every LogRecord emitted while a request
    is in flight. Registered once in `app/main.py` on the root logger so
    any `logging.getLogger(...)` call anywhere in the codebase picks it
    up for free -- no per-module changes needed.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id()
        return True


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER)
        request_id = incoming.strip() if incoming and incoming.strip() else str(uuid.uuid4())
        token = _request_id_ctx.set(request_id)
        request.state.request_id = request_id
        try:
            response = await call_next(request)
        finally:
            _request_id_ctx.reset(token)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
