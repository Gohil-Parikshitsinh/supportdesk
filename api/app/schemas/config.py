import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ConfigIssueResponse(BaseModel):
    path: str
    line: int | None
    message: str


class ConfigValidateRequest(BaseModel):
    yaml_text: str


class ConfigValidateResponse(BaseModel):
    valid: bool
    errors: list[ConfigIssueResponse] = []
    warnings: list[ConfigIssueResponse] = []


class ConfigCreateRequest(BaseModel):
    yaml_text: str


class TenantConfigResponse(BaseModel):
    id: uuid.UUID
    version: int
    yaml_text: str
    parsed: dict[str, Any]
    is_active: bool
    created_by: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class TenantConfigSummaryResponse(BaseModel):
    """Used in GET /v1/config/versions -- omits yaml_text/parsed so
    listing every version of a (possibly large) config doesn't ship the
    full text of each one over the wire."""

    id: uuid.UUID
    version: int
    is_active: bool
    created_by: str | None
    created_at: datetime

    model_config = {"from_attributes": True}
