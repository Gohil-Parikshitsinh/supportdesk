"""Redis-backed rate limiting for the chat and auth-sensitive endpoint
groups (Phase 7 hardening -- "rate limiting per API key and per IP ...
for chat and auth endpoints").

- Chat (`POST /v1/chat/messages`; `WS /v1/chat/ws` already has its own
  per-connection limiter from Phase 4, untouched here -- this middleware
  only ever sees `http` scope requests, never `websocket`): protects the
  LLM-call path from being used as a cost amplifier.
- Auth-sensitive (`/v1/admin/*` -- tenant creation behind the platform
  admin secret; `/v1/api-keys/*` -- key issuance/listing/revocation):
  protects against credential/secret brute-forcing and key-management
  abuse.

Two independent counters per request (fixed window, Redis `INCR` +
`EXPIRE NX`): one keyed by the caller's API key (hashed -- the same
`hash_api_key` used for real auth, so this never logs/stores a raw key),
one by client IP (`X-Forwarded-For`'s first hop if present -- Caddy sits
in front in every real deploy -- else the connecting socket). A request
is rejected (429, `Retry-After` header) if *either* counter is already
over budget; a request with no Authorization header at all (e.g. an
invalid auth attempt) is rate-limited by IP only.

Self-contained: reads its own env vars, never extends `app.core.config.
Settings` or any file outside `app/middleware/` -- see this package's
`__init__.py` and docs/DECISIONS.md P7-004.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.redis import get_redis
from app.core.security import hash_api_key

CHAT_PATH_PREFIXES = ("/v1/chat",)
AUTH_PATH_PREFIXES = ("/v1/admin", "/v1/api-keys")

_WINDOW_SECONDS = int(os.environ.get("RATE_LIMIT_WINDOW_SECONDS", "60"))
_CHAT_LIMIT_PER_KEY = int(os.environ.get("RATE_LIMIT_CHAT_PER_KEY", "30"))
_CHAT_LIMIT_PER_IP = int(os.environ.get("RATE_LIMIT_CHAT_PER_IP", "60"))
_AUTH_LIMIT_PER_KEY = int(os.environ.get("RATE_LIMIT_AUTH_PER_KEY", "20"))
_AUTH_LIMIT_PER_IP = int(os.environ.get("RATE_LIMIT_AUTH_PER_IP", "40"))
# Set RATE_LIMIT_ENABLED=false to disable outright (e.g. a unit test that
# wants to hammer an endpoint without a real Redis); defaults on.
_ENABLED = os.environ.get("RATE_LIMIT_ENABLED", "true").lower() not in ("false", "0", "")


def _group_for(path: str) -> tuple[str, int, int] | None:
    if path.startswith(CHAT_PATH_PREFIXES):
        return "chat", _CHAT_LIMIT_PER_KEY, _CHAT_LIMIT_PER_IP
    if path.startswith(AUTH_PATH_PREFIXES):
        return "auth", _AUTH_LIMIT_PER_KEY, _AUTH_LIMIT_PER_IP
    return None


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _api_key_identity(request: Request) -> str | None:
    authorization = request.headers.get("authorization")
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    raw_key = authorization.split(" ", 1)[1].strip()
    if not raw_key:
        return None
    return hash_api_key(raw_key)


async def _incr_and_check(key: str, limit: int) -> tuple[bool, int]:
    redis = get_redis()
    current = await redis.incr(key)
    if current == 1:
        await redis.expire(key, _WINDOW_SECONDS)
    return current <= limit, current


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if not _ENABLED or request.method == "OPTIONS":
            return await call_next(request)

        group = _group_for(request.url.path)
        if group is None:
            return await call_next(request)
        group_name, per_key_limit, per_ip_limit = group

        ip = _client_ip(request)
        ip_ok, _ = await _incr_and_check(
            f"ratelimit:{group_name}:ip:{ip}", per_ip_limit
        )
        if not ip_ok:
            return _too_many_requests()

        key_identity = _api_key_identity(request)
        if key_identity is not None:
            key_ok, _ = await _incr_and_check(
                f"ratelimit:{group_name}:key:{key_identity}", per_key_limit
            )
            if not key_ok:
                return _too_many_requests()

        return await call_next(request)


def _too_many_requests() -> JSONResponse:
    response = JSONResponse(
        status_code=429,
        content={
            "error": {
                "code": "rate_limited",
                "message": "Too many requests. Please slow down and try again shortly.",
                "details": {},
            }
        },
    )
    response.headers["Retry-After"] = str(_WINDOW_SECONDS)
    return response
