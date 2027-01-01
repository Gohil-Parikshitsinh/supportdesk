import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_client import enqueue_deliver_webhook, run_after_commit
from app.models.webhook_delivery import WebhookDelivery
from app.models.webhook_endpoint import WebhookEndpoint
from app.services.secrets.crypto import encrypt

SECRET_BYTES = 32


async def create_webhook(
    session: AsyncSession, *, tenant_id: uuid.UUID, url: str, events: list[str], enabled: bool
) -> tuple[WebhookEndpoint, str]:
    raw_secret = secrets.token_hex(SECRET_BYTES)
    endpoint = WebhookEndpoint(
        tenant_id=tenant_id, url=url, secret=encrypt(raw_secret), events=events, enabled=enabled
    )
    session.add(endpoint)
    await session.flush()
    return endpoint, raw_secret


async def list_webhooks(session: AsyncSession) -> list[WebhookEndpoint]:
    result = await session.execute(select(WebhookEndpoint).order_by(WebhookEndpoint.created_at))
    return list(result.scalars().all())


async def get_webhook(session: AsyncSession, endpoint_id: uuid.UUID) -> WebhookEndpoint | None:
    result = await session.execute(
        select(WebhookEndpoint).where(WebhookEndpoint.id == endpoint_id)
    )
    return result.scalar_one_or_none()


async def update_webhook(
    session: AsyncSession,
    endpoint: WebhookEndpoint,
    *,
    url: str | None,
    events: list[str] | None,
    enabled: bool | None,
) -> WebhookEndpoint:
    if url is not None:
        endpoint.url = url
    if events is not None:
        endpoint.events = events
    if enabled is not None:
        endpoint.enabled = enabled
    await session.flush()
    return endpoint


async def delete_webhook(session: AsyncSession, endpoint: WebhookEndpoint) -> None:
    await session.delete(endpoint)
    await session.flush()


async def list_deliveries(session: AsyncSession, endpoint_id: uuid.UUID) -> list[WebhookDelivery]:
    result = await session.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.endpoint_id == endpoint_id)
        .order_by(WebhookDelivery.created_at.desc())
    )
    return list(result.scalars().all())


def _build_envelope(tenant_id: uuid.UUID, event: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "event": event,
        "occurred_at": datetime.now(UTC).isoformat(),
        "tenant_id": str(tenant_id),
        "data": data,
    }


async def _dispatch(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    endpoint: WebhookEndpoint,
    event: str,
    data: dict[str, Any],
) -> WebhookDelivery:
    envelope = _build_envelope(tenant_id, event, data)
    delivery = WebhookDelivery(
        tenant_id=tenant_id,
        endpoint_id=endpoint.id,
        event=event,
        payload=envelope,
        status="pending",
        attempts=0,
    )
    session.add(delivery)
    await session.flush()
    # W4A-003: enqueue only after this transaction actually commits --
    # see `run_after_commit`'s own docstring for why (a worker that
    # dequeues immediately must never race the row it needs to read).
    delivery_id = str(delivery.id)
    endpoint_id = str(endpoint.id)
    run_after_commit(
        session,
        lambda: enqueue_deliver_webhook(
            tenant_id=str(tenant_id),
            delivery_id=delivery_id,
            endpoint_id=endpoint_id,
            event=event,
            payload=envelope,
            attempt=1,
        ),
    )
    return delivery


async def emit_event(
    session: AsyncSession, *, tenant_id: uuid.UUID, event: str, data: dict[str, Any]
) -> list[WebhookDelivery]:
    """Fans `event` out to every enabled endpoint subscribed to it (an
    endpoint with `events` containing `*` is subscribed to everything).
    Creates one webhook_deliveries row and enqueues one `deliver_webhook`
    task per matching endpoint."""
    endpoints = await list_webhooks(session)
    deliveries = []
    for endpoint in endpoints:
        if not endpoint.enabled:
            continue
        if event not in endpoint.events and "*" not in endpoint.events:
            continue
        deliveries.append(
            await _dispatch(session, tenant_id=tenant_id, endpoint=endpoint, event=event, data=data)
        )
    return deliveries


async def send_test_webhook(
    session: AsyncSession, *, tenant_id: uuid.UUID, endpoint: WebhookEndpoint
) -> WebhookDelivery:
    """Always delivers to `endpoint`, bypassing its `events` subscription
    filter -- a test ping is explicitly targeted, not fanned out."""
    return await _dispatch(
        session,
        tenant_id=tenant_id,
        endpoint=endpoint,
        event="ping",
        data={"message": "This is a test webhook delivery from SupportDesk."},
    )
