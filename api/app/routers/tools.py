import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scope
from app.core.errors import AppError
from app.core.security import ADMIN_SCOPE
from app.db.session import get_db
from app.models.tool import Tool
from app.schemas.common import error_responses
from app.schemas.tools import (
    SkippedOperationResponse,
    ToolImportRequest,
    ToolImportResponse,
    ToolPatchRequest,
    ToolResponse,
    ToolSecretRequest,
    ToolSecretResponse,
)
from app.services.secrets.service import get_secret
from app.services.tools.openapi_import import SpecParseError, SpecTooLargeError
from app.services.tools.service import (
    get_tool,
    import_tools,
    list_tools,
    set_tool_secret,
    update_tool,
)
from app.services.tools.ssrf_guard import UnsafeImportUrlError

router = APIRouter(prefix="/v1/tools", tags=["tools"])


async def _to_tool_response(session: AsyncSession, tool: Tool) -> ToolResponse:
    secret_last_four = None
    if tool.secret_ref:
        try:
            secret_row = await get_secret(session, uuid.UUID(tool.secret_ref))
        except ValueError:
            secret_row = None
        if secret_row is not None:
            secret_last_four = secret_row.last_four
    return ToolResponse(
        id=tool.id,
        name=tool.name,
        description=tool.description,
        method=tool.method,
        path=tool.path,
        base_url=tool.base_url,
        input_schema=tool.input_schema,
        enabled=tool.enabled,
        source_url=tool.source_url,
        has_secret=tool.secret_ref is not None,
        secret_last_four=secret_last_four,
        created_at=tool.created_at,
    )


@router.post(
    "/import",
    response_model=ToolImportResponse,
    responses=error_responses(401, 403, 422),
)
async def import_tools_endpoint(
    body: ToolImportRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> ToolImportResponse:
    try:
        report = await import_tools(
            session,
            tenant_id=auth.tenant_id,
            spec_text=body.spec_text,
            url=body.url,
            base_url_override=body.base_url,
        )
    except (SpecTooLargeError, SpecParseError, UnsafeImportUrlError) as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "validation_error", str(exc)
        ) from exc
    return ToolImportResponse(
        added=report.added,
        changed=report.changed,
        removed=report.removed,
        skipped=[
            SkippedOperationResponse(
                operation_id=s.operation_id, method=s.method, path=s.path, reason=s.reason
            )
            for s in report.skipped
        ],
    )


@router.get("", response_model=list[ToolResponse], responses=error_responses(401, 403))
async def list_tools_endpoint(
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> list[ToolResponse]:
    tools = await list_tools(session)
    return [await _to_tool_response(session, t) for t in tools]


@router.patch(
    "/{tool_id}", response_model=ToolResponse, responses=error_responses(401, 403, 404)
)
async def patch_tool_endpoint(
    tool_id: uuid.UUID,
    body: ToolPatchRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> ToolResponse:
    tool = await get_tool(session, tool_id)
    if tool is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Tool not found")
    tool = await update_tool(session, tool, enabled=body.enabled, description=body.description)
    return await _to_tool_response(session, tool)


@router.put(
    "/{tool_id}/secret",
    response_model=ToolSecretResponse,
    responses=error_responses(401, 403, 404),
)
async def set_tool_secret_endpoint(
    tool_id: uuid.UUID,
    body: ToolSecretRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> ToolSecretResponse:
    tool = await get_tool(session, tool_id)
    if tool is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Tool not found")
    tool = await set_tool_secret(session, tool, tenant_id=auth.tenant_id, value=body.value)
    assert tool.secret_ref is not None
    secret_row = await get_secret(session, uuid.UUID(tool.secret_ref))
    assert secret_row is not None
    return ToolSecretResponse(id=secret_row.id, secret_last_four=secret_row.last_four)
