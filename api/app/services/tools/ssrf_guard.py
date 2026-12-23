"""Basic SSRF guard, shared by `POST /v1/tools/import`'s URL path AND
(W4A-010) every actual tool *call* (`app/services/tools/client.py::
call_tool`).

Rejects a URL whose host resolves to a private/loopback/link-local/
reserved address, UNLESS the host is explicitly allow-listed (the three
mock-tenant Compose services + localhost, for local dev/tests -- see
app/core/config.py's `allowed_tool_import_hosts`/
`allowed_tool_execution_hosts`). A real deployment's tenants point tool
imports/calls at their own public API, so this only ever blocks an
accidental or malicious attempt to make the API server send a request to
an internal-network URL on the caller's behalf.

Re-resolves DNS and re-checks every time it's called (never caches a
"this host was fine last time" verdict) -- called fresh at import time
*and* at every single tool-call time (never once at import and trusted
thereafter), so a hostname that resolves to a public IP when a tool is
imported/validated but is later repointed (DNS rebinding) at a private
IP by the time a call is actually made is still caught right before that
call goes out, not just once, earlier, when it happened to look safe.
"""

import ipaddress
import socket
from urllib.parse import urlparse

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

    try:
        addrinfo = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise error_cls(f"Could not resolve host {host!r}: {exc}") from exc

    for _family, _, _, _, sockaddr in addrinfo:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise error_cls(
                f"URL host {host!r} resolves to a private/internal address ({ip}); "
                "refusing to send a request to it"
            )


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
    spec was first imported."""
    _assert_safe_url(
        url,
        allowed_hosts=get_settings().allowed_tool_execution_hosts,
        error_cls=UnsafeToolUrlError,
    )
