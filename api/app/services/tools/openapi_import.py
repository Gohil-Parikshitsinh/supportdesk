"""Turns an OpenAPI 3.0/3.1 document into a list of importable tool specs.

Deliberately hand-rolled instead of pulling in a full OpenAPI parsing
library: the subset needed here (operations -> flat JSON Schema args,
local $ref resolution) is small, and a hand-rolled parser makes "skip this
one operation with a clear reason instead of failing the whole import" (a
hard requirement -- see the prompt's Guardrails) straightforward to get
right operation-by-operation.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
import yaml

from app.services.tools.ssrf_guard import assert_safe_import_url

MAX_SPEC_BYTES = 1_000_000
MAX_OPERATIONS = 200
_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_MAX_REF_DEPTH = 20
# Header params with these names are dropped silently (not surfaced as a
# tool arg, and don't make the operation unimportable) because call_tool
# manages both itself: Authorization from the tool's own decrypted secret,
# Idempotency-Key freshly generated per call.
_MANAGED_HEADERS = {"authorization", "idempotency-key"}


class SpecTooLargeError(ValueError):
    pass


class SpecParseError(ValueError):
    pass


@dataclass
class ImportedToolSpec:
    name: str
    description: str
    method: str
    path: str
    input_schema: dict[str, Any]
    base_url: str


@dataclass
class SkippedOperation:
    operation_id: str | None
    method: str
    path: str
    reason: str


@dataclass
class ParsedImport:
    tools: list[ImportedToolSpec] = field(default_factory=list)
    skipped: list[SkippedOperation] = field(default_factory=list)


def _to_snake_case(operation_id: str) -> str:
    name = re.sub(r"[^a-zA-Z0-9]+", "_", operation_id).strip("_").lower()
    return name or "unnamed_operation"


def fetch_spec_text(url: str) -> str:
    """Fetches a spec from a URL, after the SSRF guard and a size cap.
    Raises SpecTooLargeError/UnsafeImportUrlError rather than returning
    partial content."""
    assert_safe_import_url(url)
    with httpx.Client(timeout=10.0, follow_redirects=False) as client:
        resp = client.get(url)
        resp.raise_for_status()
        if len(resp.content) > MAX_SPEC_BYTES:
            raise SpecTooLargeError(
                f"Spec at {url} is {len(resp.content)} bytes, over the {MAX_SPEC_BYTES} limit"
            )
        return resp.text


def load_spec_document(text: str) -> dict[str, Any]:
    if len(text.encode("utf-8")) > MAX_SPEC_BYTES:
        raise SpecTooLargeError(f"Spec text is over the {MAX_SPEC_BYTES} byte limit")
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise SpecParseError(f"Spec is neither valid JSON nor valid YAML: {exc}") from exc
    if not isinstance(doc, dict):
        raise SpecParseError("Spec document must be a JSON/YAML object")
    return doc


def _resolve_ref(ref: str, root: dict[str, Any]) -> Any:
    if not ref.startswith("#/"):
        raise SpecParseError(f"Only local $refs are supported, got: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise SpecParseError(f"Could not resolve $ref: {ref}")
        node = node[part]
    return node


def _deref(node: Any, root: dict[str, Any], depth: int = 0) -> Any:
    """Recursively resolves every $ref under `node`. A depth cap guards
    against a pathological or cyclic spec instead of recursing forever."""
    if depth > _MAX_REF_DEPTH:
        raise SpecParseError("$ref nesting too deep (possible cycle)")
    if isinstance(node, dict):
        if "$ref" in node and isinstance(node["$ref"], str):
            resolved = _resolve_ref(node["$ref"], root)
            return _deref(resolved, root, depth + 1)
        return {k: _deref(v, root, depth + 1) for k, v in node.items()}
    if isinstance(node, list):
        return [_deref(item, root, depth + 1) for item in node]
    return node


def _base_url_from_spec(spec: dict[str, Any], base_url_override: str | None) -> str | None:
    if base_url_override:
        return base_url_override.rstrip("/")
    servers = spec.get("servers")
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        url = servers[0].get("url")
        if isinstance(url, str) and url:
            return url.rstrip("/")
    return None


def _collect_operations(spec: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        return []
    operations = []
    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        for method in _HTTP_METHODS:
            operation = path_item.get(method)
            if isinstance(operation, dict):
                operations.append((path, method, operation))
    return operations


def _merged_parameters(
    path_item: dict[str, Any], operation: dict[str, Any], root: dict[str, Any]
) -> list[dict[str, Any]]:
    shared = path_item.get("parameters", []) or []
    own = operation.get("parameters", []) or []
    return [_deref(p, root) for p in [*shared, *own]]


def _build_input_schema(
    *, parameters: list[dict[str, Any]], operation: dict[str, Any], root: dict[str, Any]
) -> dict[str, Any] | str:
    """Returns the merged JSON Schema, or a string skip-reason."""
    properties: dict[str, Any] = {}
    required: list[str] = []

    for param in parameters:
        location = param.get("in")
        name = param.get("name")
        if location == "header" and isinstance(name, str) and name.lower() in _MANAGED_HEADERS:
            # Auth and idempotency are handled by call_tool itself (the
            # decrypted secret and a fresh key per call), never surfaced
            # as a tool arg -- so a header param with one of these names
            # is silently dropped instead of making the whole operation
            # unimportable.
            continue
        if location in ("header", "cookie"):
            return f"unsupported parameter location: {location} ({name})"
        if not name:
            continue
        schema = dict(param.get("schema") or {"type": "string"})
        schema["x-supportdesk-in"] = location
        if "description" in param and "description" not in schema:
            schema["description"] = param["description"]
        properties[name] = schema
        if param.get("required"):
            required.append(name)

    request_body = operation.get("requestBody")
    if isinstance(request_body, dict):
        content = request_body.get("content") or {}
        if "application/json" in content:
            body_schema = _deref(content["application/json"].get("schema") or {}, root)
            body_type = body_schema.get("type", "object" if "properties" in body_schema else None)
            if body_type not in (None, "object"):
                return f"request body schema root type {body_type!r} is not an object"
            if any(k in body_schema for k in ("oneOf", "anyOf", "allOf")):
                return "oneOf/anyOf/allOf at the request body root is not supported"
            for name, prop_schema in (body_schema.get("properties") or {}).items():
                prop_schema = dict(prop_schema)
                prop_schema["x-supportdesk-in"] = "body"
                properties[name] = prop_schema
            required.extend(body_schema.get("required") or [])
        elif content:
            return f"unsupported request body content type(s): {sorted(content.keys())}"

    return {
        "type": "object",
        "properties": properties,
        "required": sorted(set(required)),
    }


def parse_openapi_spec(
    spec: dict[str, Any], *, base_url_override: str | None = None
) -> ParsedImport:
    operations = _collect_operations(spec)
    if len(operations) > MAX_OPERATIONS:
        raise SpecTooLargeError(
            f"Spec has {len(operations)} operations, over the {MAX_OPERATIONS} limit"
        )

    base_url = _base_url_from_spec(spec, base_url_override)
    result = ParsedImport()
    paths = spec.get("paths", {})

    for path, method, operation in operations:
        operation_id = operation.get("operationId")
        name = (
            _to_snake_case(operation_id) if operation_id else _to_snake_case(f"{method}_{path}")
        )
        description = (
            operation.get("description")
            or operation.get("summary")
            or f"{method.upper()} {path}"
        )

        if base_url is None:
            result.skipped.append(
                SkippedOperation(
                    operation_id=operation_id,
                    method=method.upper(),
                    path=path,
                    reason="no base_url: spec has no `servers` entry and none was provided",
                )
            )
            continue

        path_item = paths.get(path, {})
        parameters = _merged_parameters(path_item, operation, spec)
        schema_or_reason = _build_input_schema(
            parameters=parameters, operation=operation, root=spec
        )
        if isinstance(schema_or_reason, str):
            result.skipped.append(
                SkippedOperation(
                    operation_id=operation_id,
                    method=method.upper(),
                    path=path,
                    reason=schema_or_reason,
                )
            )
            continue

        result.tools.append(
            ImportedToolSpec(
                name=name,
                description=description,
                method=method.upper(),
                path=path,
                input_schema=schema_or_reason,
                base_url=base_url,
            )
        )

    return result


def default_base_url_from_import_url(url: str) -> str:
    parsed = urlparse(url)
    return urljoin(f"{parsed.scheme}://{parsed.netloc}", "/")
