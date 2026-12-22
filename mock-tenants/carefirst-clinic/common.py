"""Shared helpers for a mock tenant backend API (Phase 2).

Duplicated byte-for-byte across mock-tenants/*/common.py rather than
imported from a shared package: each mock tenant is its own standalone
deployable (own Dockerfile, own Compose service), not a consumer of the
api/ package, so there is no workspace boundary to share code across
cleanly without adding one just for ~70 lines.
"""

import hashlib
import hmac
import os
import time
from typing import Any

from fastapi import Header, HTTPException

MOCK_API_TOKEN = os.environ.get("MOCK_API_TOKEN", "change-me-mock-token")

# Mutable at runtime via POST /admin/webhook-secret: the seed script learns
# the webhook signing secret SupportDesk generated (shown once, at
# POST /v1/webhooks time) and relays it here so this mock API can verify
# inbound webhook signatures without the two ever sharing a database.
_webhook_secret: str | None = os.environ.get("WEBHOOK_SECRET") or None

_idempotency_cache: dict[str, tuple[int, Any]] = {}

_received_webhook_events: list[dict[str, Any]] = []


def get_webhook_secret() -> str | None:
    return _webhook_secret


def set_webhook_secret(value: str) -> None:
    global _webhook_secret
    _webhook_secret = value


def received_webhook_events() -> list[dict[str, Any]]:
    return _received_webhook_events


def log_received_webhook_event(envelope: dict[str, Any]) -> None:
    _received_webhook_events.append(envelope)


def require_bearer_token(authorization: str | None = Header(default=None)) -> None:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or malformed Authorization header")
    token = authorization.split(" ", 1)[1].strip()
    if not hmac.compare_digest(token, MOCK_API_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid bearer token")


def get_idempotent_response(key: str | None) -> tuple[int, Any] | None:
    if not key:
        return None
    return _idempotency_cache.get(key)


def remember_idempotent_response(key: str | None, status_code: int, body: Any) -> None:
    if key:
        _idempotency_cache[key] = (status_code, body)


def sign_payload(secret: str, timestamp: int, raw_body: bytes) -> str:
    message = f"{timestamp}.".encode() + raw_body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_signature(
    secret: str, header_value: str, raw_body: bytes, tolerance_seconds: int = 300
) -> tuple[bool, str]:
    """Constant-time on the actual comparison (hmac.compare_digest)."""
    parts: dict[str, str] = {}
    for item in header_value.split(","):
        if "=" not in item:
            continue
        k, _, v = item.partition("=")
        parts[k] = v

    t = parts.get("t")
    v1 = parts.get("v1")
    if t is None or v1 is None:
        return False, "missing t or v1 in signature header"
    try:
        timestamp = int(t)
    except ValueError:
        return False, "non-integer timestamp"
    if abs(time.time() - timestamp) > tolerance_seconds:
        return False, "timestamp outside tolerance (stale or replayed)"

    expected = sign_payload(secret, timestamp, raw_body)
    if not hmac.compare_digest(expected, v1):
        return False, "signature mismatch"
    return True, "ok"
