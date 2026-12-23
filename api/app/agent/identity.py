"""Server-issued customer identity for widget chat (W4A-001).

`customer_ref` on a chat request is caller-supplied and MUST NEVER be
trusted for an ownership check on its own -- see
`app/agent/policy.py::validate()` step 5 and docs/CONTRACTS.md "Customer
identity". A tenant whose widget needs tool calls that are scoped to a
specific customer (e.g. "look up *my* loan") mints a short-lived,
tamper-evident `customer_token` through the admin-scoped
`POST /v1/chat/customer-tokens` endpoint (its own trusted backend calls
this with an admin key, after authenticating its own end user by
whatever means it already uses) and hands that token to its widget,
which passes it back as `customer_token` on `POST /v1/chat/messages` /
the `user.message` WS frame. Without a valid token, `customer_ref` is
treated as an unverified display label only: any proposed tool call that
needs to check resource ownership against it escalates to a human rather
than executing (see `app/agent/policy.py`).

An admin-scope caller (the tenant's own dashboard chat playground, or any
other admin-key-authenticated integration) is already a trusted
tenant-side actor -- its `customer_ref` is treated as verified without a
token (see `app/routers/chat.py`).

Tokens are opaque Fernet ciphertexts over `f"{tenant_id}:{customer_ref}"`
-- tamper-evident and TTL-enforced via `Fernet.decrypt(..., ttl=...)`,
reusing the one app-wide `secrets_key` (`app/services/secrets/crypto.py`)
rather than inventing a second secret to manage.
"""

import uuid

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

# 24h: long enough for one widget session, short enough that a leaked
# token (e.g. via browser devtools on a shared machine) doesn't grant
# standing access.
DEFAULT_TOKEN_TTL_SECONDS = 24 * 3600


def _fernet() -> Fernet:
    return Fernet(get_settings().secrets_key.encode("utf-8"))


def mint_customer_token(tenant_id: uuid.UUID, customer_ref: str) -> str:
    """Admin-scope only -- see `POST /v1/chat/customer-tokens`
    (`app/routers/chat.py`). `customer_ref` must be non-empty; the caller
    (the tenant's own backend) is responsible for having already
    authenticated this as its real customer's identity."""
    payload = f"{tenant_id}:{customer_ref}".encode()
    return _fernet().encrypt(payload).decode("utf-8")


def verify_customer_token(
    token: str, tenant_id: uuid.UUID, *, ttl_seconds: int = DEFAULT_TOKEN_TTL_SECONDS
) -> str | None:
    """Returns the verified `customer_ref` the token was minted for, or
    `None` if it's missing, malformed, expired, tampered with, or was
    minted for a *different* tenant (Fernet alone can't catch that last
    one -- the tenant_id is encoded in the plaintext payload precisely so
    this check can)."""
    try:
        payload = _fernet().decrypt(token.encode("utf-8"), ttl=ttl_seconds).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
    tenant_part, sep, customer_ref = payload.partition(":")
    if not sep or tenant_part != str(tenant_id) or not customer_ref:
        return None
    return customer_ref
