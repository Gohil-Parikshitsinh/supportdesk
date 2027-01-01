import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class WebhookCreateRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    events: list[str] = Field(min_length=1)
    enabled: bool = True


class WebhookPatchRequest(BaseModel):
    url: str | None = None
    events: list[str] | None = None
    enabled: bool | None = None


class WebhookResponse(BaseModel):
    id: uuid.UUID
    url: str
    events: list[str]
    enabled: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class WebhookCreatedResponse(WebhookResponse):
    """Returned only once, at creation time -- see docs/DECISIONS.md
    D-003's api_keys precedent for the same "shown once" pattern."""

    secret: str


class WebhookDeliveryResponse(BaseModel):
    id: uuid.UUID
    endpoint_id: uuid.UUID
    event: str
    payload: dict[str, Any]
    status: str
    attempts: int
    last_error: str | None
    created_at: datetime

    model_config = {"from_attributes": True}
