import uuid

from pydantic import BaseModel


class MeResponse(BaseModel):
    tenant_id: uuid.UUID
    tenant_name: str
    tenant_slug: str
    key_id: uuid.UUID
    scopes: list[str]
