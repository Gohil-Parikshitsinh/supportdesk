import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scope
from app.core.errors import AppError
from app.core.security import ADMIN_SCOPE
from app.db.session import get_db
from app.schemas.api_key import ApiKeyCreatedResponse, ApiKeyCreateRequest, ApiKeyResponse
from app.schemas.common import error_responses
from app.services.api_keys import get_api_key, issue_api_key, list_api_keys, revoke_api_key

router = APIRouter(prefix="/v1/api-keys", tags=["api-keys"])


@router.post(
    "",
    response_model=ApiKeyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 403),
)
async def create_api_key(
    body: ApiKeyCreateRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> ApiKeyCreatedResponse:
    api_key, raw_key = await issue_api_key(
        session, tenant_id=auth.tenant_id, name=body.name, admin=body.admin
    )
    return ApiKeyCreatedResponse(
        id=api_key.id,
        name=api_key.name,
        key=raw_key,
        key_prefix=api_key.key_prefix,
        scopes=api_key.scopes,
        created_at=api_key.created_at,
    )


@router.get("", response_model=list[ApiKeyResponse], responses=error_responses(401, 403))
async def list_api_keys_endpoint(
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> list[ApiKeyResponse]:
    keys = await list_api_keys(session)
    return [ApiKeyResponse.model_validate(k) for k in keys]


@router.delete(
    "/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses(401, 403, 404),
)
async def revoke_api_key_endpoint(
    key_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> None:
    api_key = await get_api_key(session, key_id)
    if api_key is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "API key not found")
    await revoke_api_key(session, api_key)
