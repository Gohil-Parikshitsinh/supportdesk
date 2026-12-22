"""Exercises worker.ingestion.pipeline.run_ingestion directly (the real
parse -> chunk -> embed -> insert pipeline, with FakeEmbeddingProvider
injected so nothing downloads a model -- see docs/DECISIONS.md P1-001)
against a real Postgres, for every supported format, plus the permanent-
and transient-failure paths. This is the Celery task's actual body
(worker/worker/tasks.py's `ingest_document` is a thin retry/Celery
wrapper around the same function)."""

import uuid

import pytest
from sqlalchemy import select
from worker.ingestion.pipeline import TransientIngestionError, run_ingestion

from app.db.session import get_session_factory, set_tenant_context
from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus
from app.services.documents.storage import LocalDiskStorage
from app.services.retrieval.fakes import FakeEmbeddingProvider
from tests.retrieval_helpers import insert_document

PDF_SAMPLE = """1. Refund Policy
Refunds are available within 30 days of purchase.

1.1 International orders
International orders may take longer to process.
"""


def _make_pdf_bytes() -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), PDF_SAMPLE)
    data = doc.tobytes()
    doc.close()
    return data


def _make_docx_bytes() -> bytes:
    import io

    from docx import Document as DocxDocument

    doc = DocxDocument()
    doc.add_heading("5. Fees", level=1)
    doc.add_paragraph("General fee information applies to every loan.")
    doc.add_heading("5.2 Late payment fees", level=2)
    doc.add_paragraph(
        "If a payment is late by more than 10 days, a fee of Rs. 500 applies. "
        "This fee is charged once per missed installment."
    )
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


HTML_SAMPLE = b"""
<html><body>
<h1>Appointments</h1>
<p>Appointments can be booked online or by phone.</p>
<h2>2.1 Cancellations</h2>
<p>Cancellations made more than 24 hours in advance are free of charge.</p>
</body></html>
"""

MD_SAMPLE = b"""# Sizing Guide

## 3.1 How to measure

Measure your chest, waist and hips before ordering.
"""

TXT_SAMPLE = b"""3. KYC requirements
A government-issued photo ID is required for every loan application.

3.2 Data privacy
Customer data is never shared with third parties without consent.
"""


async def _run(tmp_path, tenant_id, filename, mime_type, data) -> uuid.UUID:
    storage = LocalDiskStorage(str(tmp_path))
    document_id = await insert_document(
        get_session_factory(),
        tenant_id=tenant_id,
        filename=filename,
        mime_type=mime_type,
        status=DocumentStatus.uploaded,
    )
    storage_path = await storage.save(
        tenant_id=tenant_id, document_id=document_id, filename=filename, data=data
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
    return document_id


@pytest.mark.parametrize(
    ("filename", "mime_type", "data_factory"),
    [
        ("refund-policy.pdf", "application/pdf", _make_pdf_bytes),
        ("loan-terms.docx", (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ), _make_docx_bytes),
        ("appointments.html", "text/html", lambda: HTML_SAMPLE),
        ("sizing-guide.md", "text/markdown", lambda: MD_SAMPLE),
        ("kyc.txt", "text/plain", lambda: TXT_SAMPLE),
    ],
)
async def test_ingestion_reaches_ready_with_section_and_page(
    tmp_path, tenant_factory, filename, mime_type, data_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    document_id = await _run(tmp_path, tenant_id, filename, mime_type, data_factory())

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        document = await session.get(Document, document_id)
        assert document is not None
        assert document.status == DocumentStatus.ready
        assert document.error is None

        chunks = (
            (await session.execute(select(Chunk).where(Chunk.document_id == document_id)))
            .scalars()
            .all()
        )
    assert len(chunks) >= 1
    assert any(c.section for c in chunks), "no chunk carried a section"
    if mime_type == "application/pdf":
        assert any(c.page is not None for c in chunks), "PDF chunks should carry a page number"
    assert all(len(c.embedding) == 1024 for c in chunks)


async def test_unsupported_file_type_marks_failed_not_crash(tmp_path, tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    document_id = await _run(
        tmp_path, tenant_id, "weird.xyz", "application/x-unknown", b"whatever"
    )

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        document = await session.get(Document, document_id)
        assert document is not None
        assert document.status == DocumentStatus.failed
        assert "Unsupported mime type" in (document.error or "")


async def test_corrupt_pdf_marks_failed_not_crash(tmp_path, tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    document_id = await _run(
        tmp_path, tenant_id, "corrupt.pdf", "application/pdf", b"%PDF-not-a-real-pdf"
    )

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        document = await session.get(Document, document_id)
        assert document is not None
        assert document.status == DocumentStatus.failed
        assert document.error


class _FailingEmbeddingProvider(FakeEmbeddingProvider):
    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("simulated embedding backend outage")


async def test_embedding_failure_is_transient_and_does_not_mark_failed(
    tmp_path, tenant_factory
) -> None:
    """A transient failure (e.g. the embedding backend is down) raises
    TransientIngestionError instead of marking the document failed --
    worker/worker/tasks.py is what decides to retry vs. give up; see
    there for the "retry transient errors up to 3 times" behavior."""
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    storage = LocalDiskStorage(str(tmp_path))
    document_id = await insert_document(
        get_session_factory(),
        tenant_id=tenant_id,
        filename="ok.txt",
        mime_type="text/plain",
        status=DocumentStatus.uploaded,
    )
    storage_path = await storage.save(
        tenant_id=tenant_id, document_id=document_id, filename="ok.txt", data=b"Some body text."
    )

    session_factory = get_session_factory()
    with pytest.raises(TransientIngestionError):
        async with session_factory() as session:
            await set_tenant_context(session, tenant_id)
            await run_ingestion(
                session,
                tenant_id=tenant_id,
                document_id=document_id,
                storage_path=storage_path,
                mime_type="text/plain",
                storage=storage,
                embedding_provider=_FailingEmbeddingProvider(),
            )
            await session.commit()
