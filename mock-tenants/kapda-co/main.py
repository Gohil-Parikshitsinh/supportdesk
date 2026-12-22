"""Mock tenant backend API: Kapda & Co, a D2C clothing brand (Phase 2).

Not part of the api/ or worker/ uv workspace -- a standalone FastAPI app
with its own Dockerfile/Compose service, exactly like a real tenant's own
backend that SupportDesk's tool-import/call_tool would talk to.
"""

import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from common import (
    get_idempotent_response,
    get_webhook_secret,
    log_received_webhook_event,
    received_webhook_events,
    remember_idempotent_response,
    require_bearer_token,
    set_webhook_secret,
    verify_signature,
)
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

app = FastAPI(title="Kapda & Co mock API", version="1.0.0")

_NOW = datetime.now(UTC)


class Order(BaseModel):
    order_id: str
    status: Literal["placed", "shipped", "delivered", "cancelled"]
    amount_inr: int
    delivered_at: datetime | None = None


_ORDERS: dict[str, Order] = {
    "KC-1001": Order(
        order_id="KC-1001", status="delivered", amount_inr=1499, delivered_at=_NOW - timedelta(days=2)
    ),
    "KC-1002": Order(
        order_id="KC-1002", status="delivered", amount_inr=2999, delivered_at=_NOW - timedelta(days=20)
    ),
    "KC-1003": Order(order_id="KC-1003", status="shipped", amount_inr=799, delivered_at=None),
}
_REFUNDS: dict[str, dict[str, Any]] = {}
_EXCHANGES: dict[str, dict[str, Any]] = {}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get(
    "/orders/{order_id}",
    operation_id="get_order",
    summary="Get an order's status and amount",
    dependencies=[Depends(require_bearer_token)],
)
def get_order(order_id: str) -> Order:
    order = _ORDERS.get(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"No such order: {order_id}")
    return order


class RefundRequest(BaseModel):
    order_id: str
    amount_inr: Annotated[int, Field(gt=0)]
    reason: str = Field(min_length=1, max_length=500)


@app.post(
    "/refunds",
    operation_id="create_refund",
    summary="Initiate a refund for a delivered order",
    status_code=201,
    dependencies=[Depends(require_bearer_token)],
)
def create_refund(
    body: RefundRequest, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")
) -> dict[str, Any]:
    cached = get_idempotent_response(idempotency_key)
    if cached:
        return cached[1]  # type: ignore[no-any-return]

    order = _ORDERS.get(body.order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"No such order: {body.order_id}")
    if order.status != "delivered":
        raise HTTPException(
            status_code=409, detail=f"Order {body.order_id} is not delivered (status: {order.status})"
        )
    if body.amount_inr > order.amount_inr:
        raise HTTPException(
            status_code=422,
            detail=f"Refund amount {body.amount_inr} exceeds order amount {order.amount_inr}",
        )

    refund_id = f"RF-{uuid.uuid4().hex[:8]}"
    result = {
        "refund_id": refund_id,
        "order_id": body.order_id,
        "amount_inr": body.amount_inr,
        "reason": body.reason,
        "status": "initiated",
    }
    _REFUNDS[refund_id] = result
    remember_idempotent_response(idempotency_key, 201, result)
    return result


class ExchangeRequest(BaseModel):
    order_id: str
    new_size: str = Field(min_length=1, max_length=10)


@app.post(
    "/exchanges",
    operation_id="create_exchange",
    summary="Exchange a delivered order's item for a different size",
    status_code=201,
    dependencies=[Depends(require_bearer_token)],
)
def create_exchange(
    body: ExchangeRequest, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")
) -> dict[str, Any]:
    cached = get_idempotent_response(idempotency_key)
    if cached:
        return cached[1]  # type: ignore[no-any-return]

    order = _ORDERS.get(body.order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"No such order: {body.order_id}")
    if order.status != "delivered":
        raise HTTPException(
            status_code=409, detail=f"Order {body.order_id} is not delivered (status: {order.status})"
        )

    exchange_id = f"EX-{uuid.uuid4().hex[:8]}"
    result = {
        "exchange_id": exchange_id,
        "order_id": body.order_id,
        "new_size": body.new_size,
        "status": "initiated",
    }
    _EXCHANGES[exchange_id] = result
    remember_idempotent_response(idempotency_key, 201, result)
    return result


@app.post("/webhooks/supportdesk", operation_id="receive_supportdesk_webhook", include_in_schema=False)
async def receive_supportdesk_webhook(
    request: Request, x_supportdesk_signature: str | None = Header(default=None)
) -> dict[str, Any]:
    secret = get_webhook_secret()
    raw_body = await request.body()
    if secret is None:
        raise HTTPException(status_code=503, detail="Webhook secret not configured yet")
    if not x_supportdesk_signature:
        raise HTTPException(status_code=401, detail="Missing X-SupportDesk-Signature header")
    ok, reason = verify_signature(secret, x_supportdesk_signature, raw_body)
    if not ok:
        raise HTTPException(status_code=401, detail=f"Signature verification failed: {reason}")
    envelope = await request.json()
    log_received_webhook_event(envelope)
    return {"received": True}


@app.get("/webhooks/received", include_in_schema=False)
def list_received_webhooks() -> list[dict[str, Any]]:
    """Test-only introspection endpoint, not part of the imported tool
    surface (include_in_schema=False) -- lets integration tests confirm a
    delivered event actually arrived and was accepted."""
    return received_webhook_events()


@app.post("/admin/webhook-secret", include_in_schema=False, dependencies=[Depends(require_bearer_token)])
def admin_set_webhook_secret(body: dict[str, str] = Body(...)) -> dict[str, bool]:
    set_webhook_secret(body["secret"])
    return {"ok": True}


@app.get("/admin/time", include_in_schema=False)
def admin_time() -> dict[str, float]:
    return {"unix": time.time()}
