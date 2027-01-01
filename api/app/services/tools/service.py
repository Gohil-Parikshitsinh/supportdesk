"""DB-backed tool import/CRUD. See openapi_import.py for the pure spec ->
ImportedToolSpec parsing step this wraps with upsert-by-name semantics.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tool import Tool
from app.services.secrets.service import store_secret
from app.services.tools.openapi_import import (
    ImportedToolSpec,
    SkippedOperation,
    default_base_url_from_import_url,
    fetch_spec_text,
    load_spec_document,
    parse_openapi_spec,
)


@dataclass
class ToolImportReport:
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    skipped: list[SkippedOperation] = field(default_factory=list)


def _tool_differs(tool: Tool, spec: ImportedToolSpec) -> bool:
    return (
        tool.description != spec.description
        or tool.method != spec.method
        or tool.path != spec.path
        or tool.input_schema != spec.input_schema
        or tool.base_url != spec.base_url
    )


async def import_tools(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    spec_text: str | None,
    url: str | None,
    base_url_override: str | None,
) -> ToolImportReport:
    if spec_text is not None:
        raw_text = spec_text
        source = "inline"
        fallback_base_url = base_url_override
    elif url is not None:
        raw_text = fetch_spec_text(url)
        source = url
        fallback_base_url = base_url_override or default_base_url_from_import_url(url).rstrip("/")
    else:
        raise ValueError("Either spec_text or url must be given")

    spec = load_spec_document(raw_text)
    parsed = parse_openapi_spec(spec, base_url_override=fallback_base_url)

    existing_result = await session.execute(select(Tool))
    existing_by_name = {t.name: t for t in existing_result.scalars().all()}
    existing_from_this_source = {
        name: t for name, t in existing_by_name.items() if t.source_url == source
    }

    report = ToolImportReport(skipped=parsed.skipped)
    seen_names: set[str] = set()

    for spec_tool in parsed.tools:
        seen_names.add(spec_tool.name)
        existing = existing_by_name.get(spec_tool.name)
        if existing is None:
            session.add(
                Tool(
                    tenant_id=tenant_id,
                    name=spec_tool.name,
                    description=spec_tool.description,
                    method=spec_tool.method,
                    path=spec_tool.path,
                    input_schema=spec_tool.input_schema,
                    base_url=spec_tool.base_url,
                    source_url=source,
                    enabled=False,
                )
            )
            report.added.append(spec_tool.name)
        elif _tool_differs(existing, spec_tool):
            existing.description = spec_tool.description
            existing.method = spec_tool.method
            existing.path = spec_tool.path
            existing.input_schema = spec_tool.input_schema
            existing.base_url = spec_tool.base_url
            existing.source_url = source
            report.changed.append(spec_tool.name)

    for name, tool in existing_from_this_source.items():
        if name not in seen_names and tool.enabled:
            tool.enabled = False
            report.removed.append(name)

    await session.flush()
    return report


async def list_tools(session: AsyncSession) -> list[Tool]:
    result = await session.execute(select(Tool).order_by(Tool.name))
    return list(result.scalars().all())


async def get_tool(session: AsyncSession, tool_id: uuid.UUID) -> Tool | None:
    result = await session.execute(select(Tool).where(Tool.id == tool_id))
    return result.scalar_one_or_none()


async def get_tool_by_name(session: AsyncSession, name: str) -> Tool | None:
    result = await session.execute(select(Tool).where(Tool.name == name))
    return result.scalar_one_or_none()


async def update_tool(
    session: AsyncSession, tool: Tool, *, enabled: bool | None, description: str | None
) -> Tool:
    if enabled is not None:
        tool.enabled = enabled
    if description is not None:
        tool.description = description
    await session.flush()
    return tool


async def set_tool_secret(
    session: AsyncSession, tool: Tool, *, tenant_id: uuid.UUID, value: str
) -> Tool:
    secret = await store_secret(session, tenant_id=tenant_id, kind="tool", value=value)
    tool.secret_ref = str(secret.id)
    await session.flush()
    return tool
