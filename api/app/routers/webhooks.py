import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scope
from app.core.errors import AppError
from app.core.security import ADMIN_SCOPE
from app.db.session import get_db
from app.models.webhook_endpoint import WebhookEndpoint
from app.schemas.common import error_responses
from app.schemas.webhooks import (
    WebhookCreatedResponse,
    WebhookCreateRequest,
    WebhookDeliveryResponse,
    WebhookPatchRequest,
    WebhookResponse,
)
from app.services.webhooks.service import (
    create_webhook,
    delete_webhook,
    get_webhook,
    list_deliveries,
    list_webhooks,
    send_test_webhook,
    update_webhook,
)

router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])


async def _get_or_404(session: AsyncSession, endpoint_id: uuid.UUID) -> WebhookEndpoint:
    endpoint = await get_webhook(session, endpoint_id)
    if endpoint is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Webhook endpoint not found")
    return endpoint


@router.post(
    "",
    response_model=WebhookCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 403),
)
async def create_webhook_endpoint(
    body: WebhookCreateRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> WebhookCreatedResponse:
    endpoint, raw_secret = await create_webhook(
        session, tenant_id=auth.tenant_id, url=body.url, events=body.events, enabled=body.enabled
    )
    return WebhookCreatedResponse(
        id=endpoint.id,
        url=endpoint.url,
        events=endpoint.events,
        enabled=endpoint.enabled,
        created_at=endpoint.created_at,
        secret=raw_secret,
    )


@router.get("", response_model=list[WebhookResponse], responses=error_responses(401, 403))
async def list_webhooks_endpoint(
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> list[WebhookResponse]:
    endpoints = await list_webhooks(session)
    return [WebhookResponse.model_validate(e) for e in endpoints]


@router.get(
    "/{endpoint_id}", response_model=WebhookResponse, responses=error_responses(401, 403, 404)
)
async def get_webhook_endpoint(
    endpoint_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> WebhookResponse:
    endpoint = await _get_or_404(session, endpoint_id)
    return WebhookResponse.model_validate(endpoint)


@router.patch(
    "/{endpoint_id}", response_model=WebhookResponse, responses=error_responses(401, 403, 404)
)
async def patch_webhook_endpoint(
    endpoint_id: uuid.UUID,
    body: WebhookPatchRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> WebhookResponse:
    endpoint = await _get_or_404(session, endpoint_id)
    endpoint = await update_webhook(
        session, endpoint, url=body.url, events=body.events, enabled=body.enabled
    )
    return WebhookResponse.model_validate(endpoint)


@router.delete(
    "/{endpoint_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses(401, 403, 404),
)
async def delete_webhook_endpoint(
    endpoint_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> None:
    endpoint = await _get_or_404(session, endpoint_id)
    await delete_webhook(session, endpoint)


@router.get(
    "/{endpoint_id}/deliveries",
    response_model=list[WebhookDeliveryResponse],
    responses=error_responses(401, 403, 404),
)
async def list_webhook_deliveries_endpoint(
    endpoint_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> list[WebhookDeliveryResponse]:
    await _get_or_404(session, endpoint_id)
    deliveries = await list_deliveries(session, endpoint_id)
    return [WebhookDeliveryResponse.model_validate(d) for d in deliveries]


@router.post(
    "/{endpoint_id}/test",
    response_model=WebhookDeliveryResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses=error_responses(401, 403, 404),
)
async def test_webhook_endpoint(
    endpoint_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> WebhookDeliveryResponse:
    endpoint = await _get_or_404(session, endpoint_id)
    delivery = await send_test_webhook(session, tenant_id=auth.tenant_id, endpoint=endpoint)
    return WebhookDeliveryResponse.model_validate(delivery)
