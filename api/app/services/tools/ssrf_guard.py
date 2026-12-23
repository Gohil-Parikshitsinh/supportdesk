"""Basic SSRF guard, shared by `POST /v1/tools/import`'s URL path AND
(W4A-010) every actual tool *call* (`app/services/tools/client.py::
call_tool`).

Rejects a URL whose host resolves to a private/loopback/link-local/
reserved address, UNLESS the host is explicitly allow-listed (the three
mock-tenant Compose services + localhost, for local dev/tests -- see
app/core/config.py's `allowed_tool_import_hosts`/
`allowed_tool_execution_hosts`; the latter defaults to empty in
production -- see docker-compose.prod.yml). A real deployment's tenants
point tool imports/calls at their own public API, so this only ever
blocks an accidental or malicious attempt to make the API server send a
request to an internal-network URL on the caller's behalf.

Re-resolves DNS and re-checks every time it's called (never caches a
"this host was fine last time" verdict) -- called fresh at import time
*and* at every single tool-call time (never once at import and trusted
thereafter), so a hostname that resolves to a public IP when a tool is
imported/validated but is later repointed (DNS rebinding) at a private
IP by the time a call is actually made is still caught right before that
call goes out, not just once, earlier, when it happened to look safe.

Tool-call-time validation goes one step further than a plain re-check
(Codex review finding on this same PR): `assert_safe_tool_execution_url`
alone resolves DNS itself, but httpx/httpcore would otherwise resolve
the same hostname *again*, independently, at actual connect time --
nothing stops those two resolutions from returning different addresses
(DNS rebinding between the check and the connect). `safe_tool_transport`
closes that gap by pinning the real TCP connection to the exact address
this module validated, via a custom `httpcore` network backend --
DNS is resolved exactly once per request, and whatever address passed
the check is the address the connection actually uses.
"""

import ipaddress
import socket
from collections.abc import AsyncIterator
from urllib.parse import urlparse

import httpcore
import httpx

from app.core.config import get_settings


class UnsafeImportUrlError(ValueError):
    pass


class UnsafeToolUrlError(ValueError):
    pass


def _assert_safe_url(
    url: str, *, allowed_hosts: list[str], error_cls: type[ValueError]
) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise error_cls(f"Unsupported URL scheme: {parsed.scheme!r}")
    host = parsed.hostname
    if not host:
        raise error_cls("URL has no host")

    if host in allowed_hosts:
        return

    _first_safe_ip(host, error_cls=error_cls)


def _first_safe_ip(host: str, *, error_cls: type[ValueError]) -> str:
    """Resolves `host`, rejects it if *any* resolved address is private/
    loopback/link-local/reserved (not just the first one), and returns
    the first resolved address -- the one `socket`/`httpcore` would
    itself connect to first. Returning (not just validating) this address
    is what lets `_PinnedResolutionBackend` connect to the exact address
    it checked, rather than trusting a second, independent resolution."""
    try:
        addrinfo = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise error_cls(f"Could not resolve host {host!r}: {exc}") from exc
    if not addrinfo:
        raise error_cls(f"Could not resolve host {host!r}: no addresses returned")

    for _family, _, _, _, sockaddr in addrinfo:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise error_cls(
                f"URL host {host!r} resolves to a private/internal address ({ip}); "
                "refusing to send a request to it"
            )
    return str(ipaddress.ip_address(addrinfo[0][4][0]))


def assert_safe_import_url(url: str) -> None:
    _assert_safe_url(
        url,
        allowed_hosts=get_settings().allowed_tool_import_hosts,
        error_cls=UnsafeImportUrlError,
    )


def assert_safe_tool_execution_url(url: str) -> None:
    """Called by `app/services/tools/client.py::call_tool` immediately
    before every real HTTP request to a tenant's tool -- see module
    docstring for why this is re-checked at call time rather than relying
    on whatever `assert_safe_import_url` decided when the tool's OpenAPI
    spec was first imported. `call_tool` also uses `safe_tool_transport()`
    for the request itself, which re-validates (and pins) at the actual
    TCP-connect step -- this function alone cannot close the gap between
    its own DNS resolution and a later, independent one."""
    _assert_safe_url(
        url,
        allowed_hosts=get_settings().allowed_tool_execution_hosts,
        error_cls=UnsafeToolUrlError,
    )


class _PinnedResolutionBackend(httpcore.AnyIOBackend):
    """Resolves DNS exactly once, inside `connect_tcp` (the actual
    connection step), and connects straight to the one address that
    passed the SSRF check -- closing the TOCTOU window between
    `assert_safe_tool_execution_url`'s own resolution and whatever
    httpcore's default backend would otherwise resolve independently at
    connect time (DNS rebinding). `host` stays the original hostname for
    TLS SNI/certificate-hostname verification (httpcore's connection
    passes the *origin* host to `start_tls`, not whatever `connect_tcp`
    itself returns or connects to) -- only the raw TCP destination is
    pinned.
    """

    def __init__(self, *, allowed_hosts: list[str]) -> None:
        super().__init__()
        self._allowed_hosts = allowed_hosts

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: object = None,
    ) -> httpcore.AsyncNetworkStream:
        target = host
        if host not in self._allowed_hosts:
            target = _first_safe_ip(host, error_cls=UnsafeToolUrlError)
        return await super().connect_tcp(
            target,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,  # type: ignore[arg-type]
        )


class _ResponseStream(httpx.AsyncByteStream):
    def __init__(self, httpcore_stream: object) -> None:
        self._httpcore_stream = httpcore_stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for part in self._httpcore_stream:  # type: ignore[attr-defined]
            yield part

    async def aclose(self) -> None:
        aclose = getattr(self._httpcore_stream, "aclose", None)
        if aclose is not None:
            await aclose()


class SSRFSafeToolTransport(httpx.AsyncBaseTransport):
    """An `httpx` transport, for tool-call requests only, that pins the
    real TCP connection to the exact address `_first_safe_ip` validated
    -- see `_PinnedResolutionBackend`'s own docstring."""

    def __init__(self) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            network_backend=_PinnedResolutionBackend(
                allowed_hosts=get_settings().allowed_tool_execution_hosts
            ),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        assert isinstance(request.stream, httpx.AsyncByteStream)
        req = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        resp = await self._pool.handle_async_request(req)
        return httpx.Response(
            status_code=resp.status,
            headers=resp.headers,
            stream=_ResponseStream(resp.stream),
            extensions=resp.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


def safe_tool_transport() -> SSRFSafeToolTransport:
    return SSRFSafeToolTransport()
