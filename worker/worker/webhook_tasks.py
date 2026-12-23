"""`deliver_webhook`: POSTs one webhook event to one tenant endpoint and
tracks the attempt in `webhook_deliveries`. Self-schedules its own retries
(via `apply_async(countdown=...)` on itself) instead of using Celery's
built-in `self.retry` -- the backoff schedule is a specific, tested
product requirement (~1m/5m/30m/2h/6h, 6 attempts max), not "whatever
Celery's default exponential backoff computes", so making each attempt's
timing an explicit, inspectable value here is more reliable than tuning
`retry_backoff`/`retry_jitter` settings to match.
"""

import json
import uuid
from typing import Any

import httpx
from app.models.webhook_delivery import WebhookDelivery
from app.models.webhook_endpoint import WebhookEndpoint
from app.services.secrets.crypto import decrypt
from app.services.webhooks.signing import build_signature_header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from worker.celery_app import celery_app
from worker.tenant_context import with_tenant_context

MAX_ATTEMPTS = 6
# Seconds to wait before the next attempt, indexed by (attempt - 1) --
# i.e. after attempt 1 fails, wait BACKOFF_SECONDS[0] before attempt 2.
BACKOFF_SECONDS = [60, 300, 1800, 7200, 21600]
REQUEST_TIMEOUT_SECONDS = 10.0


def _canonical_body(payload: dict[str, Any]) -> bytes:
    """The exact bytes that get signed AND sent -- signing a
    re-serialization of the same dict at verify time would only work if
    both sides serialize identically, so this is the single function both
    the signer and the httpx.post call below use."""
    return json.dumps(payload, sort_keys=True, default=str).encode("utf-8")


async def _deliver_once(
    session: AsyncSession,
    *,
    tenant_id: str,
    delivery_id: str,
    endpoint_id: str,
    event: str,
    payload: dict[str, Any],
    attempt: int = 1,
) -> dict[str, Any]:
    """The actual delivery logic, as a plain async function taking an
    already tenant-scoped session. Split out from `deliver_webhook` (the
    Celery-task-wrapped version below, which supplies that session via
    `with_tenant_context`'s own `asyncio.run`) so tests can call it
    directly against their own session/event loop -- `with_tenant_context`
    runs `asyncio.run()`, which cannot be nested inside the event loop an
    `async def test_...` is already running on.
    """
    delivery_result = await session.execute(
        select(WebhookDelivery).where(WebhookDelivery.id == uuid.UUID(delivery_id))
    )
    delivery = delivery_result.scalar_one_or_none()
    endpoint_result = await session.execute(
        select(WebhookEndpoint).where(WebhookEndpoint.id == uuid.UUID(endpoint_id))
    )
    endpoint = endpoint_result.scalar_one_or_none()

    if delivery is None or endpoint is None:
        # Tenant/endpoint/delivery deleted since this was enqueued (or --
        # thanks to RLS -- belongs to a different tenant than the task
        # claims). Nothing to do; do not retry a delivery that can't be
        # found.
        return {"status": "skipped", "reason": "delivery or endpoint not found"}

    secret = decrypt(endpoint.secret)
    raw_body = _canonical_body(payload)
    signature = build_signature_header(secret, raw_body)

    error: str | None = None
    status_code: int | None = None
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.post(
                endpoint.url,
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-SupportDesk-Signature": signature,
                    "X-SupportDesk-Event": event,
                    "X-SupportDesk-Delivery": delivery_id,
                },
            )
        status_code = response.status_code
        if status_code >= 400:
            error = f"HTTP {status_code}: {response.text[:500]}"
    except httpx.HTTPError as exc:
        error = f"{type(exc).__name__}: {exc}"

    delivery.attempts = attempt
    if error is None:
        delivery.status = "delivered"
        delivery.last_error = None
        await session.flush()
        return {"status": "delivered", "status_code": status_code}

    delivery.last_error = error
    if attempt >= MAX_ATTEMPTS:
        delivery.status = "failed"
        await session.flush()
        return {"status": "failed", "error": error}

    delivery.status = "pending"
    await session.flush()

    countdown = BACKOFF_SECONDS[attempt - 1]
    deliver_webhook.apply_async(
        kwargs={
            "tenant_id": tenant_id,
            "delivery_id": delivery_id,
            "endpoint_id": endpoint_id,
            "event": event,
            "payload": payload,
            "attempt": attempt + 1,
        },
        countdown=countdown,
    )
    return {"status": "retry_scheduled", "next_attempt": attempt + 1, "countdown": countdown}


@celery_app.task(name="supportdesk.deliver_webhook")  # type: ignore[untyped-decorator]
@with_tenant_context
async def deliver_webhook(session: AsyncSession, *, tenant_id: str, **kwargs: Any) -> dict[str, Any]:
    return await _deliver_once(session, tenant_id=tenant_id, **kwargs)
