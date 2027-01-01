import uuid

import httpx
import pytest

from app.middleware import rate_limit


@pytest.fixture(autouse=True)
def _low_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keeps these tests fast and deterministic without waiting on the
    real 60s window: patch the module-level thresholds directly (they're
    read once from env at import time -- see rate_limit.py's own
    docstring on why it never extends app.core.config.Settings).

    `_ENABLED` is forced True here regardless of the ambient
    RATE_LIMIT_ENABLED env var: api/.env and .github/workflows/ci.yml
    both set RATE_LIMIT_ENABLED=false so the *rest* of the test suite
    (which shares one "unknown" IP bucket under httpx's ASGITransport,
    since there's no real socket) isn't rate-limited by a production
    feature it isn't testing -- see docs/DECISIONS.md P7-005.
    """
    monkeypatch.setattr(rate_limit, "_ENABLED", True)
    monkeypatch.setattr(rate_limit, "_CHAT_LIMIT_PER_IP", 2)
    monkeypatch.setattr(rate_limit, "_CHAT_LIMIT_PER_KEY", 2)
    monkeypatch.setattr(rate_limit, "_AUTH_LIMIT_PER_IP", 2)
    monkeypatch.setattr(rate_limit, "_AUTH_LIMIT_PER_KEY", 2)
    monkeypatch.setattr(rate_limit, "_WINDOW_SECONDS", 60)


def _unique_ip_headers() -> dict[str, str]:
    return {"X-Forwarded-For": f"203.0.113.{uuid.uuid4().int % 250}"}


async def test_chat_endpoint_rate_limited_per_ip(client: httpx.AsyncClient) -> None:
    headers = _unique_ip_headers()
    statuses = []
    for _ in range(3):
        resp = await client.post(
            "/v1/chat/messages",
            json={"text": "hi", "client_msg_id": str(uuid.uuid4())},
            headers={**headers, "Authorization": f"Bearer sd_pub_{uuid.uuid4().hex}"},
        )
        statuses.append(resp.status_code)
    assert statuses[:2].count(429) == 0
    assert statuses[2] == 429


async def test_chat_rate_limit_response_has_retry_after(client: httpx.AsyncClient) -> None:
    headers = _unique_ip_headers()
    for _ in range(2):
        await client.post(
            "/v1/chat/messages",
            json={"text": "hi", "client_msg_id": str(uuid.uuid4())},
            headers={**headers, "Authorization": f"Bearer sd_pub_{uuid.uuid4().hex}"},
        )
    resp = await client.post(
        "/v1/chat/messages",
        json={"text": "hi", "client_msg_id": str(uuid.uuid4())},
        headers={**headers, "Authorization": f"Bearer sd_pub_{uuid.uuid4().hex}"},
    )
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "rate_limited"
    assert "Retry-After" in resp.headers


async def test_auth_group_endpoints_rate_limited_per_ip(client: httpx.AsyncClient) -> None:
    headers = _unique_ip_headers()
    statuses = []
    for _ in range(3):
        resp = await client.get(
            "/v1/api-keys",
            headers={**headers, "Authorization": f"Bearer sd_live_{uuid.uuid4().hex}"},
        )
        statuses.append(resp.status_code)
    assert statuses[2] == 429


async def test_unrelated_endpoints_are_not_rate_limited(client: httpx.AsyncClient) -> None:
    headers = _unique_ip_headers()
    for _ in range(5):
        resp = await client.get("/health", headers=headers)
        assert resp.status_code == 200


async def test_same_api_key_from_different_ips_still_counted(client: httpx.AsyncClient) -> None:
    """Per-key counting is independent of per-IP counting -- the same key
    hammering from many IPs still gets capped."""
    shared_key = f"sd_pub_{uuid.uuid4().hex}"
    statuses = []
    for _ in range(3):
        resp = await client.post(
            "/v1/chat/messages",
            json={"text": "hi", "client_msg_id": str(uuid.uuid4())},
            headers={
                "X-Forwarded-For": f"198.51.100.{uuid.uuid4().int % 250}",
                "Authorization": f"Bearer {shared_key}",
            },
        )
        statuses.append(resp.status_code)
    assert statuses[2] == 429
