"""Security response headers (Phase 7 hardening).

Applied to every response from this service. Caddy (deploy/caddy/Caddyfile)
adds its own copy of most of these at the edge too (defense in depth --
these headers also need to be correct for anyone hitting the API
directly, e.g. in CI or `docker compose -f docker-compose.prod.yml`
without Caddy in front, and for local `make up` dev).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    # This is a JSON API, never framed -- deny outright rather than
    # same-origin (the web app and the API are different origins/ports
    # even behind Caddy's path-based routing in some deploys).
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    # Conservative default-deny; the API serves no camera/mic/etc.
    "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
    # Harmless when served over plain HTTP (browsers ignore HSTS on
    # non-HTTPS responses) and correct for the real deploy, where Caddy
    # terminates TLS and this header reaches the browser as-is.
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in _HEADERS.items():
            response.headers.setdefault(name, value)
        return response
