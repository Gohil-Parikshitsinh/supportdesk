from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scope
from app.core.errors import AppError
from app.core.security import ADMIN_SCOPE
from app.db.session import get_db
from app.schemas.common import error_responses
from app.schemas.config import (
    ConfigCreateRequest,
    ConfigIssueResponse,
    ConfigValidateRequest,
    ConfigValidateResponse,
    TenantConfigResponse,
    TenantConfigSummaryResponse,
)
from app.services.config.service import (
    ConfigValidationError,
    activate_version,
    create_config_version,
    get_active_config_row,
    get_config_version,
    list_config_versions,
    validate_config,
)
from app.services.config.validator import ConfigIssue

router = APIRouter(prefix="/v1/config", tags=["config"])


def _to_issue_responses(issues: list[ConfigIssue]) -> list[ConfigIssueResponse]:
    return [ConfigIssueResponse(path=i.path, line=i.line, message=i.message) for i in issues]


@router.post(
    "/validate",
    response_model=ConfigValidateResponse,
    responses=error_responses(401, 403),
)
async def validate_config_endpoint(
    body: ConfigValidateRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> ConfigValidateResponse:
    """Dry run: validates without writing anything."""
    outcome = await validate_config(session, body.yaml_text)
    return ConfigValidateResponse(
        valid=outcome.valid,
        errors=_to_issue_responses(outcome.errors),
        warnings=_to_issue_responses(outcome.warnings),
    )


@router.post(
    "",
    response_model=TenantConfigResponse,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 403, 422),
)
async def create_config_endpoint(
    body: ConfigCreateRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> TenantConfigResponse:
    try:
        config = await create_config_version(
            session,
            tenant_id=auth.tenant_id,
            yaml_text=body.yaml_text,
            actor=f"api_key:{auth.key_id}",
        )
    except ConfigValidationError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "validation_error",
            "Config YAML failed validation",
            details={
                "errors": [i.__dict__ for i in exc.outcome.errors],
                "warnings": [i.__dict__ for i in exc.outcome.warnings],
            },
        ) from exc
    return TenantConfigResponse.model_validate(config)


@router.get("", response_model=TenantConfigResponse, responses=error_responses(401, 403, 404))
async def get_active_config_endpoint(
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> TenantConfigResponse:
    row = await get_active_config_row(session)
    if row is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "No active config version")
    return TenantConfigResponse.model_validate(row)


@router.get(
    "/versions",
    response_model=list[TenantConfigSummaryResponse],
    responses=error_responses(401, 403),
)
async def list_config_versions_endpoint(
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> list[TenantConfigSummaryResponse]:
    versions = await list_config_versions(session)
    return [TenantConfigSummaryResponse.model_validate(v) for v in versions]


@router.get(
    "/versions/{version}",
    response_model=TenantConfigResponse,
    responses=error_responses(401, 403, 404),
)
async def get_config_version_endpoint(
    version: int,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> TenantConfigResponse:
    row = await get_config_version(session, version)
    if row is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Config version not found")
    return TenantConfigResponse.model_validate(row)


@router.post(
    "/versions/{version}/activate",
    response_model=TenantConfigResponse,
    responses=error_responses(401, 403, 404),
)
async def activate_config_version_endpoint(
    version: int,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> TenantConfigResponse:
    row = await activate_version(
        session, tenant_id=auth.tenant_id, version=version, actor=f"api_key:{auth.key_id}"
    )
    if row is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Config version not found")
    return TenantConfigResponse.model_validate(row)
