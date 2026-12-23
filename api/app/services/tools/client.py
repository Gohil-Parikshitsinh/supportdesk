"""`call_tool`: validates args, builds the HTTP request, and calls a
tenant's tool. No policy checks live here (disabled is the only thing
`call_tool` itself refuses) -- allow/deny/escalate decisions are the
Phase 4 policy validator's job, which calls this *after* approving.
"""

import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import jsonschema
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.secrets.service import decrypt_secret_ref
from app.services.tools.service import get_tool_by_name
from app.services.tools.ssrf_guard import (
    UnsafeToolUrlError,
    assert_safe_tool_execution_url,
    safe_tool_transport,
)

TIMEOUT_SECONDS = 10.0
MAX_RETRIES = 2
# Retried on 5xx/timeout -- methods whose HTTP semantics make a repeat
# call safe. POST is excluded even though every call also carries an
# Idempotency-Key, to match the literal "retries idempotent methods"
# requirement -- see docs/DECISIONS.md P2-* for the explicit call-out.
IDEMPOTENT_METHODS = {"GET", "PUT", "DELETE", "HEAD"}


class ToolNotFoundError(Exception):
    pass


class ToolDisabledError(Exception):
    pass


class ToolArgsInvalidError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class ToolCallError(Exception):
    pass


@dataclass
class ToolResult:
    status_code: int
    body: Any
    duration_ms: int


def _split_args(input_schema: dict[str, Any], args: dict[str, Any]) -> tuple[
    dict[str, Any], dict[str, Any], dict[str, Any]
]:
    """Routes each arg into (path, query, body) by the `x-supportdesk-in`
    marker the importer stamped onto each property -- see
    app/services/tools/openapi_import.py."""
    properties = input_schema.get("properties", {})
    path_args: dict[str, Any] = {}
    query_args: dict[str, Any] = {}
    body_args: dict[str, Any] = {}
    for name, value in args.items():
        location = properties.get(name, {}).get("x-supportdesk-in", "query")
        if location == "path":
            path_args[name] = value
        elif location == "body":
            body_args[name] = value
        else:
            query_args[name] = value
    return path_args, query_args, body_args


async def call_tool(
    session: AsyncSession, *, tenant_id: uuid.UUID, tool_name: str, args: dict[str, Any]
) -> ToolResult:
    tool = await get_tool_by_name(session, tool_name)
    if tool is None:
        raise ToolNotFoundError(f"No tool named {tool_name!r}")
    if not tool.enabled:
        raise ToolDisabledError(f"Tool {tool_name!r} is disabled")

    try:
        jsonschema.validate(instance=args, schema=tool.input_schema)
    except jsonschema.exceptions.ValidationError as exc:
        raise ToolArgsInvalidError(exc.message) from exc

    path_args, query_args, body_args = _split_args(tool.input_schema, args)

    path = tool.path
    for name, value in path_args.items():
        path = path.replace("{" + name + "}", str(value))

    url = tool.base_url.rstrip("/") + path

    # W4A-010: validate the actual destination right before sending the
    # request -- not just once, back when the tool's spec was imported
    # (`app/services/tools/openapi_import.py` only ever validates the
    # *spec* URL, never the `servers`/base URL the spec declares, which a
    # legitimately-hosted spec can still point anywhere, including a
    # loopback/private/link-local address or the cloud metadata endpoint,
    # 169.254.169.254). Re-resolves DNS fresh every call. This early check
    # alone can't close a DNS-rebinding gap against whatever the request
    # below independently resolves at connect time -- `safe_tool_transport()`
    # (used for the actual request) pins the real TCP connection to the
    # exact address this validated, so only one resolution ever happens.
    try:
        assert_safe_tool_execution_url(url)
    except UnsafeToolUrlError as exc:
        raise ToolCallError(f"Refusing to call {tool_name!r}: {exc}") from exc

    headers = {"Idempotency-Key": str(uuid.uuid4())}
    if tool.secret_ref:
        secret = await decrypt_secret_ref(session, tool.secret_ref)
        if secret:
            headers["Authorization"] = f"Bearer {secret}"

    max_attempts = 1 + (MAX_RETRIES if tool.method in IDEMPOTENT_METHODS else 0)
    start = time.monotonic()
    response: httpx.Response | None = None

    async with httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, transport=safe_tool_transport()
    ) as client:
        for attempt in range(1, max_attempts + 1):
            try:
                response = await client.request(
                    tool.method,
                    url,
                    params=query_args or None,
                    json=body_args or None,
                    headers=headers,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt == max_attempts:
                    raise ToolCallError(
                        f"{tool.method} {url} failed after {attempt} attempt(s): {exc}"
                    ) from exc
                continue
            except UnsafeToolUrlError as exc:
                # Raised from inside `safe_tool_transport()`'s connect
                # step (a host that validated above but then resolved
                # somewhere unsafe at actual connect time -- DNS
                # rebinding) -- never retried, same as the pre-check above.
                raise ToolCallError(f"Refusing to call {tool_name!r}: {exc}") from exc
            if response.status_code >= 500 and attempt < max_attempts:
                continue
            break

    assert response is not None  # the loop always either returns or raises
    duration_ms = int((time.monotonic() - start) * 1000)
    try:
        body: Any = response.json()
    except ValueError:
        body = response.text

    return ToolResult(status_code=response.status_code, body=body, duration_ms=duration_ms)
