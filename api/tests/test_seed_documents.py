"""Definition of Done: "Uploading each seed document reaches status
'ready' with chunks that carry section and page." Runs the real
parse -> chunk -> embed -> insert pipeline (worker.ingestion.pipeline.
run_ingestion) against every actual file under seed/docs/<tenant>/,
with FakeEmbeddingProvider injected -- this sandbox cannot download
BAAI/bge-m3 (see docs/DECISIONS.md P1-001), so this is the closest
honest proxy for "uploading reaches ready" available here: the exact
same production ingestion code, just with the embedding step faked.
"""

import pathlib
import uuid

import pytest
from sqlalchemy import select
from worker.ingestion.pipeline import run_ingestion

from app.db.session import get_session_factory, set_tenant_context
from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus
from app.services.documents.storage import LocalDiskStorage
from app.services.retrieval.fakes import FakeEmbeddingProvider
from tests.retrieval_helpers import insert_document

SEED_DOCS_ROOT = pathlib.Path(__file__).resolve().parents[2] / "seed" / "docs"

MIME_BY_EXTENSION = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".html": "text/html",
    ".md": "text/markdown",
    ".txt": "text/plain",
}


def _seed_files() -> list[pathlib.Path]:
    if not SEED_DOCS_ROOT.is_dir():
        return []
    return sorted(p for p in SEED_DOCS_ROOT.rglob("*") if p.is_file())


SEED_FILES = _seed_files()


@pytest.mark.skipif(not SEED_FILES, reason="seed/docs/ has no files to ingest")
@pytest.mark.parametrize("path", SEED_FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
async def test_seed_document_reaches_ready_with_section_and_page(
    tmp_path, tenant_factory, path: pathlib.Path
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    mime_type = MIME_BY_EXTENSION[path.suffix]

    storage = LocalDiskStorage(str(tmp_path))
    document_id = await insert_document(
        get_session_factory(),
        tenant_id=tenant_id,
        filename=path.name,
        mime_type=mime_type,
        status=DocumentStatus.uploaded,
    )
    storage_path = await storage.save(
        tenant_id=tenant_id, document_id=document_id, filename=path.name, data=path.read_bytes()
    )

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        await run_ingestion(
            session,
            tenant_id=tenant_id,
            document_id=document_id,
            storage_path=storage_path,
            mime_type=mime_type,
            storage=storage,
            embedding_provider=FakeEmbeddingProvider(),
        )
        await session.commit()

    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        document = await session.get(Document, document_id)
        assert document is not None
        assert document.status == DocumentStatus.ready, document.error
        chunks = (
            (await session.execute(select(Chunk).where(Chunk.document_id == document_id)))
            .scalars()
            .all()
        )

    assert len(chunks) >= 1, f"{path} produced no chunks"
    assert any(c.section for c in chunks), f"{path}: no chunk carried a section"
    if mime_type == "application/pdf":
        assert any(c.page is not None for c in chunks), f"{path}: no chunk carried a page number"
    assert all(len(c.embedding) == 1024 for c in chunks)
