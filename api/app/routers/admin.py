from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_platform_admin
from app.core.errors import AppError
from app.db.session import get_db
from app.schemas.api_key import ApiKeyCreatedResponse
from app.schemas.common import error_responses
from app.schemas.tenant import TenantCreatedResponse, TenantCreateRequest, TenantResponse
from app.services.api_keys import issue_api_key
from app.services.tenants import create_tenant, get_tenant_by_slug

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.post(
    "/tenants",
    response_model=TenantCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_platform_admin)],
    responses=error_responses(401, 409),
)
async def create_tenant_endpoint(
    body: TenantCreateRequest, session: AsyncSession = Depends(get_db)
) -> TenantCreatedResponse:
    existing = await get_tenant_by_slug(session, body.slug)
    if existing is not None:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "conflict",
            f"A tenant with slug '{body.slug}' already exists",
        )
    tenant = await create_tenant(session, name=body.name, slug=body.slug, plan=body.plan)
    api_key, raw_key = await issue_api_key(
        session, tenant_id=tenant.id, name="Initial admin key", admin=True
    )
    return TenantCreatedResponse(
        tenant=TenantResponse.model_validate(tenant),
        initial_api_key=ApiKeyCreatedResponse(
            id=api_key.id,
            name=api_key.name,
            key=raw_key,
            key_prefix=api_key.key_prefix,
            scopes=api_key.scopes,
            created_at=api_key.created_at,
        ),
    )
