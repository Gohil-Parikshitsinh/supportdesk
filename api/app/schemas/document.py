import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.document import DocumentStatus


class DocumentResponse(BaseModel):
    id: uuid.UUID
    filename: str
    mime_type: str
    status: DocumentStatus
    error: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DocumentListResponse(BaseModel):
    items: list[DocumentResponse]
    total: int
    limit: int
    offset: int


class ChunkResponse(BaseModel):
    """W4B-003: a chunk's real content by id, for
    `GET /v1/documents/chunks/{chunk_id}` -- see docs/DECISIONS.md
    W4B-003 and eval/agent/runner.py's use of this to judge groundedness
    against the actual cited text, not just the citation label."""

    id: uuid.UUID
    document_id: uuid.UUID
    content: str
    section: str | None
    page: int | None

    model_config = {"from_attributes": True}
