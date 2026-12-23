import uuid

from fastapi import APIRouter, Depends, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scope
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import ADMIN_SCOPE
from app.db.session import get_db
from app.schemas.common import error_responses
from app.schemas.document import DocumentListResponse, DocumentResponse
from app.services.documents.service import (
    FileTooLargeError,
    UnsupportedFileTypeError,
    create_document,
    delete_document,
    get_document,
    list_documents,
)
from app.services.documents.storage import LocalDiskStorage, Storage
from app.services.ingestion.enqueue import enqueue_ingest_document_after_commit

router = APIRouter(prefix="/v1/documents", tags=["documents"])


def get_storage() -> Storage:
    return LocalDiskStorage(get_settings().storage_dir)


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses=error_responses(401, 403, 413, 422),
)
async def upload_document(
    file: UploadFile,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
) -> DocumentResponse:
    if not file.filename:
        raise AppError(422, "validation_error", "A filename is required")
    data = await file.read()

    try:
        document, _is_replace = await create_document(
            session,
            storage,
            tenant_id=auth.tenant_id,
            actor=str(auth.key_id),
            filename=file.filename,
            data=data,
        )
    except UnsupportedFileTypeError as exc:
        raise AppError(422, "validation_error", str(exc)) from exc
    except FileTooLargeError as exc:
        raise AppError(413, "validation_error", str(exc)) from exc

    # W4A-003: enqueue only after this request's transaction actually
    # commits (`get_db`'s own `await session.commit()`, after this
    # endpoint returns) -- see `run_after_commit`'s docstring.
    enqueue_ingest_document_after_commit(
        session,
        tenant_id=auth.tenant_id,
        document_id=document.id,
        storage_path=document.storage_path,
        mime_type=document.mime_type,
    )
    return DocumentResponse.model_validate(document)


@router.get("", response_model=DocumentListResponse, responses=error_responses(401, 403))
async def list_documents_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> DocumentListResponse:
    documents, total = await list_documents(session, limit=limit, offset=offset)
    return DocumentListResponse(
        items=[DocumentResponse.model_validate(d) for d in documents],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{document_id}", response_model=DocumentResponse, responses=error_responses(401, 403, 404)
)
async def get_document_endpoint(
    document_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> DocumentResponse:
    document = await get_document(session, document_id)
    if document is None:
        raise AppError(404, "not_found", "Document not found")
    return DocumentResponse.model_validate(document)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses(401, 403, 404),
)
async def delete_document_endpoint(
    document_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
) -> None:
    document = await get_document(session, document_id)
    if document is None:
        raise AppError(404, "not_found", "Document not found")
    await delete_document(session, storage, document=document, actor=str(auth.key_id))
