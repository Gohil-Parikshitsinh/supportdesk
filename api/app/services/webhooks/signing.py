"""Webhook request signing: `X-SupportDesk-Signature: t=<unix>,v1=<hex
HMAC-SHA256 of "<t>.<raw body>">`. Both sides of this (this module, and
each mock tenant's own copy in mock-tenants/*/signing.py -- duplicated
rather than imported, since the mock APIs are separate deployable
projects, not consumers of the api/ package) must build the exact same
message bytes: `f"{timestamp}.".encode() + raw_body`, raw_body being the
*exact* bytes sent on the wire, not a re-serialization of the payload.
"""

import hashlib
import hmac
import time


def sign_payload(secret: str, timestamp: int, raw_body: bytes) -> str:
    message = f"{timestamp}.".encode() + raw_body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def build_signature_header(secret: str, raw_body: bytes, *, timestamp: int | None = None) -> str:
    ts = timestamp if timestamp is not None else int(time.time())
    return f"t={ts},v1={sign_payload(secret, ts, raw_body)}"


def verify_signature(
    secret: str, header_value: str, raw_body: bytes, *, tolerance_seconds: int = 300
) -> bool:
    """Constant-time on the comparison step (hmac.compare_digest) -- never
    short-circuit on a byte-by-byte `==` of attacker-influenced input."""
    parts: dict[str, str] = {}
    for item in header_value.split(","):
        if "=" not in item:
            continue
        key, _, value = item.partition("=")
        parts[key] = value

    raw_timestamp = parts.get("t")
    signature = parts.get("v1")
    if raw_timestamp is None or signature is None:
        return False
    try:
        timestamp = int(raw_timestamp)
    except ValueError:
        return False
    if abs(time.time() - timestamp) > tolerance_seconds:
        return False

    expected = sign_payload(secret, timestamp, raw_body)
    return hmac.compare_digest(expected, signature)
