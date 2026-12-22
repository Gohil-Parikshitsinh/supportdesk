import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    admin: bool = Field(
        default=False,
        description="True issues an sd_live_ admin-scope key; false issues an sd_pub_ widget key.",
    )


class ApiKeyCreatedResponse(BaseModel):
    """Returned only once, at creation time. The plaintext key is never
    retrievable again -- only key_prefix/scopes are shown afterwards."""

    id: uuid.UUID
    name: str
    key: str
    key_prefix: str
    scopes: list[str]
    created_at: datetime


class ApiKeyResponse(BaseModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}
