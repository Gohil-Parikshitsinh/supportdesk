import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.api_key import ApiKeyCreatedResponse


class TenantCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    plan: str = "trial"


class TenantResponse(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    status: str
    plan: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TenantCreatedResponse(BaseModel):
    """Response for POST /v1/admin/tenants.

    Creating a tenant also mints its first admin API key atomically --
    there would otherwise be no way to authenticate as the new tenant at
    all (every other endpoint requires a key, and a key requires an
    existing admin-scope key to create -- see docs/DECISIONS.md D-002).
    The key is shown here once, exactly like any other key creation.
    """

    tenant: TenantResponse
    initial_api_key: ApiKeyCreatedResponse
