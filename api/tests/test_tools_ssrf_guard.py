"""`_PinnedResolutionBackend`/`SSRFSafeToolTransport` -- the DNS-rebinding
closing half of the execution-time SSRF guard (W4A-010, Codex review
finding on PR #14: `assert_safe_tool_execution_url` alone resolves DNS
once to *validate*, but httpx/httpcore would otherwise resolve the same
hostname again, independently, at actual connect time -- nothing stops
those two resolutions from returning different addresses).
"""

import socket

import httpcore
import pytest

from app.services.tools.ssrf_guard import UnsafeToolUrlError, _PinnedResolutionBackend


class _FakeStream:
    pass


async def test_connect_tcp_resolves_dns_exactly_once_and_pins_to_that_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulates a DNS-rebinding host: the *first* lookup (the one the
    pinned backend itself performs, to validate) returns a safe public
    address; any *later*, independent lookup of the same host would
    return a private one instead. Asserts the backend never performs
    that second lookup -- it connects to the exact address its own,
    single resolution validated."""
    calls = {"n": 0}

    def _fake_getaddrinfo(host: str, port: object) -> list[tuple]:
        calls["n"] += 1
        if calls["n"] == 1:
            return [(socket.AF_INET, None, None, "", ("93.184.216.34", 0))]  # a real public IP
        # A later, independent resolution of the *same* host would find
        # it's been rebound to a private address -- this must never be
        # consulted by the pinned backend.
        return [(socket.AF_INET, None, None, "", ("10.0.0.1", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)

    captured: dict[str, object] = {}

    async def _fake_super_connect_tcp(
        self: object, host: str, port: int, **kwargs: object
    ) -> _FakeStream:
        captured["host"] = host
        return _FakeStream()

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", _fake_super_connect_tcp)

    backend = _PinnedResolutionBackend(allowed_hosts=[])
    stream = await backend.connect_tcp("rebinding.example", 443)

    assert isinstance(stream, _FakeStream)
    assert captured["host"] == "93.184.216.34", "must connect to the validated address"
    assert calls["n"] == 1, "must resolve DNS exactly once, not re-resolve at connect time"


async def test_connect_tcp_rejects_a_private_address_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fake_getaddrinfo(host: str, port: object) -> list[tuple]:
        return [(socket.AF_INET, None, None, "", ("127.0.0.2", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)

    connected = False

    async def _fake_super_connect_tcp(self: object, host: str, port: int, **kwargs: object) -> None:
        nonlocal connected
        connected = True

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", _fake_super_connect_tcp)

    backend = _PinnedResolutionBackend(allowed_hosts=[])
    with pytest.raises(UnsafeToolUrlError):
        await backend.connect_tcp("evil.example", 443)
    assert connected is False, "must never actually connect to a rejected address"


async def test_connect_tcp_skips_pinning_for_an_allow_listed_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An allow-listed host (e.g. the dev mock-tenant hostnames) connects
    directly by name -- no DNS resolution/pinning needed, since it's
    already explicitly trusted."""
    resolve_calls = {"n": 0}

    def _fake_getaddrinfo(host: str, port: object) -> list[tuple]:
        resolve_calls["n"] += 1
        return [(socket.AF_INET, None, None, "", ("10.0.0.1", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)

    captured: dict[str, object] = {}

    async def _fake_super_connect_tcp(
        self: object, host: str, port: int, **kwargs: object
    ) -> _FakeStream:
        captured["host"] = host
        return _FakeStream()

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", _fake_super_connect_tcp)

    backend = _PinnedResolutionBackend(allowed_hosts=["localhost"])
    stream = await backend.connect_tcp("localhost", 8080)

    assert isinstance(stream, _FakeStream)
    assert captured["host"] == "localhost"
    assert resolve_calls["n"] == 0
