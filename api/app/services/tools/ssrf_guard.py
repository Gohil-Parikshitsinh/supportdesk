"""Basic SSRF guard for POST /v1/tools/import's URL path.

Rejects a spec URL whose host resolves to a private/loopback/link-local
address, UNLESS the host is explicitly allow-listed (the three mock-tenant
Compose services + localhost, for local dev/tests -- see
app/core/config.py's `allowed_tool_import_hosts`). A real deployment's
tenants point tool imports at their own public API, so this only ever
blocks an accidental or malicious attempt to make the API server fetch an
internal-network URL on the importer's behalf.
"""

import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import get_settings


class UnsafeImportUrlError(ValueError):
    pass


def assert_safe_import_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeImportUrlError(f"Unsupported URL scheme: {parsed.scheme!r}")
    host = parsed.hostname
    if not host:
        raise UnsafeImportUrlError("URL has no host")

    if host in get_settings().allowed_tool_import_hosts:
        return

    try:
        addrinfo = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise UnsafeImportUrlError(f"Could not resolve host {host!r}: {exc}") from exc

    for _family, _, _, _, sockaddr in addrinfo:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise UnsafeImportUrlError(
                f"URL host {host!r} resolves to a private/internal address ({ip}); "
                "refusing to fetch it"
            )
