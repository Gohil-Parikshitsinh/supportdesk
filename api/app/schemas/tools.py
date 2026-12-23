import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, model_validator


class ToolImportRequest(BaseModel):
    spec_text: str | None = None
    url: str | None = None
    base_url: str | None = None

    @model_validator(mode="after")
    def _exactly_one_source(self) -> "ToolImportRequest":
        if bool(self.spec_text) == bool(self.url):
            raise ValueError("Exactly one of `spec_text` or `url` must be given")
        return self


class SkippedOperationResponse(BaseModel):
    operation_id: str | None
    method: str
    path: str
    reason: str


class ToolImportResponse(BaseModel):
    added: list[str]
    changed: list[str]
    removed: list[str]
    skipped: list[SkippedOperationResponse]


class ToolResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    method: str
    path: str
    base_url: str
    input_schema: dict[str, Any]
    enabled: bool
    source_url: str | None
    has_secret: bool
    secret_last_four: str | None
    created_at: datetime


class ToolPatchRequest(BaseModel):
    enabled: bool | None = None
    description: str | None = None


class ToolSecretRequest(BaseModel):
    value: str


class ToolSecretResponse(BaseModel):
    id: uuid.UUID
    secret_last_four: str
