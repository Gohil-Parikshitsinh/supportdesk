"""413 for oversized request bodies (Phase 7 hardening).

A `Content-Length` header over the limit is rejected immediately
(no-cost fast path, covers every normal HTTP client). As a second line
of defense against a client that omits/lies about `Content-Length` (or
streams a chunked body), the body is read incrementally and capped at
the same limit -- `/v1/documents` (multipart file upload) gets a much
larger budget than the rest of the JSON API.

Buffers the body onto `request._body`/`request._stream_consumed`
(Starlette's own caching attributes for `Request.body()`/`.json()`) so
downstream code reads it exactly like any other request -- this is the
documented way to pre-read a request body in middleware without
changing every route handler; see Starlette's own `GZipMiddleware`-style
examples for the same pattern.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_DEFAULT_MAX_BYTES = int(os.environ.get("BODY_LIMIT_DEFAULT_BYTES", str(1 * 1024 * 1024)))  # 1 MiB
_DOCUMENTS_MAX_BYTES = int(
    os.environ.get("BODY_LIMIT_DOCUMENTS_BYTES", str(25 * 1024 * 1024))
)  # 25 MiB

_OVERRIDES: tuple[tuple[str, int], ...] = (("/v1/documents", _DOCUMENTS_MAX_BYTES),)


def _limit_for(path: str) -> int:
    for prefix, limit in _OVERRIDES:
        if path.startswith(prefix):
            return limit
    return _DEFAULT_MAX_BYTES


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return await call_next(request)

        limit = _limit_for(request.url.path)

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > limit:
                    return _too_large(limit)
            except ValueError:
                pass  # malformed header; fall through to the streaming check below

        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > limit:
                return _too_large(limit)

        # Make the already-consumed stream's bytes available to every
        # downstream reader (route handlers, FastAPI's body parsing) the
        # normal way, exactly as if the stream had never been touched.
        request._body = bytes(body)  # noqa: SLF001 -- documented Starlette caching attrs
        request._stream_consumed = True  # noqa: SLF001

        return await call_next(request)


def _too_large(limit: int) -> JSONResponse:
    return JSONResponse(
        status_code=413,
        content={
            "error": {
                "code": "payload_too_large",
                "message": f"Request body exceeds the {limit} byte limit for this endpoint.",
                "details": {"limit_bytes": limit},
            }
        },
    )
