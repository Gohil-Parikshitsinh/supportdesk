"""Enqueues the `ingest_document` Celery task using the
`IngestDocumentPayload` contract already defined in
app/schemas/contracts.py (Phase 0). This is a thin client -- `api`
doesn't define or run the task itself (worker/worker/tasks.py does), it
only needs to be able to send it with the agreed-upon kwargs.
"""

import uuid

from celery import Celery
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_client import run_after_commit
from app.core.config import get_settings
from app.schemas.contracts import IngestDocumentPayload

INGEST_TASK_NAME = "supportdesk.ingest_document"


def _client() -> Celery:
    settings = get_settings()
    return Celery("supportdesk_api_client", broker=settings.redis_url, backend=settings.redis_url)


def enqueue_ingest_document(
    *, tenant_id: uuid.UUID, document_id: uuid.UUID, storage_path: str, mime_type: str
) -> None:
    payload = IngestDocumentPayload(
        tenant_id=tenant_id,
        document_id=document_id,
        storage_path=storage_path,
        mime_type=mime_type,
    )
    _client().send_task(
        INGEST_TASK_NAME,
        kwargs={
            "tenant_id": str(payload.tenant_id),
            "document_id": str(payload.document_id),
            "storage_path": payload.storage_path,
            "mime_type": payload.mime_type,
        },
    )


def enqueue_ingest_document_after_commit(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    storage_path: str,
    mime_type: str,
) -> None:
    """W4A-003: the enqueue-after-commit counterpart of
    `enqueue_ingest_document` -- see `run_after_commit`'s own docstring.
    `app/routers/documents.py`'s upload endpoint calls this instead of
    enqueuing directly, so the `ingest_document` task -- which silently
    no-ops if it can't find the document row (`run_ingestion` returns
    early on `document is None`) -- is never handed a `document_id` that
    might not be committed yet."""
    run_after_commit(
        session,
        lambda: enqueue_ingest_document(
            tenant_id=tenant_id,
            document_id=document_id,
            storage_path=storage_path,
            mime_type=mime_type,
        ),
    )
