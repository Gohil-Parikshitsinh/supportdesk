"""W4A-003: webhook delivery and document ingestion must be enqueued only
*after* their own transaction actually commits -- not before. Pre-fix,
both called `enqueue_*`/`.send_task()` before `session.commit()` ran,
so a worker that dequeues immediately (plausible: Celery's broker is
Redis, round-trip latency to it can easily beat a Postgres commit) opens
its own session/connection and, under READ COMMITTED, genuinely cannot
see a row from a transaction that hasn't committed yet -- the task then
silently no-ops rather than erroring loudly (`run_ingestion` returns
early on `document is None`; `_deliver_once` returns `{"status":
"skipped", ...}`).

These tests prove the fix at the exact mechanism the production code
uses (`app.core.celery_client.run_after_commit`): the enqueue call is
observed to happen only once the session's transaction actually commits,
by monkeypatching the low-level enqueue function and asserting it hasn't
fired yet right after the service call returns, then has fired exactly
once after `session.commit()`.
"""

import asyncio
import uuid

from app.db.session import get_session_factory, set_tenant_context
from app.models.document import Document, DocumentStatus
from app.models.webhook_endpoint import WebhookEndpoint
from app.services.documents.service import create_document
from app.services.documents.storage import LocalDiskStorage
from app.services.ingestion.enqueue import enqueue_ingest_document_after_commit
from app.services.secrets.crypto import encrypt
from app.services.webhooks.service import emit_event

TXT_SAMPLE = b"3. KYC requirements\nA government-issued photo ID is required.\n"


async def test_webhook_delivery_is_enqueued_only_after_commit(
    tenant_factory, monkeypatch
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])

    calls: list[dict] = []
    monkeypatch.setattr(
        "app.services.webhooks.service.enqueue_deliver_webhook",
        lambda **kwargs: calls.append(kwargs),
    )

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        endpoint = WebhookEndpoint(
            tenant_id=tenant_id,
            url="http://example.invalid/webhook",
            secret=encrypt("shh"),
            events=["*"],
            enabled=True,
        )
        session.add(endpoint)
        await session.flush()

        deliveries = await emit_event(
            session, tenant_id=tenant_id, event="ping", data={"message": "hi"}
        )
        assert len(deliveries) == 1

        # The transaction hasn't committed yet -- the real enqueue must
        # not have been called, or a worker that dequeued instantly would
        # race the still-uncommitted `webhook_deliveries` row.
        assert calls == [], "enqueued before the transaction committed"

        await session.commit()

    assert len(calls) == 1, "expected exactly one enqueue, after commit"
    assert calls[0]["delivery_id"] == str(deliveries[0].id)


async def test_document_ingestion_is_enqueued_only_after_commit(
    tenant_factory, tmp_path, monkeypatch
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    storage = LocalDiskStorage(str(tmp_path))

    calls: list[dict] = []
    monkeypatch.setattr(
        "app.services.ingestion.enqueue.enqueue_ingest_document",
        lambda **kwargs: calls.append(kwargs),
    )

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        document, _ = await create_document(
            session,
            storage,
            tenant_id=tenant_id,
            actor="test",
            filename="kyc.txt",
            data=TXT_SAMPLE,
        )
        document_id = document.id

        enqueue_ingest_document_after_commit(
            session,
            tenant_id=tenant_id,
            document_id=document.id,
            storage_path=document.storage_path,
            mime_type=document.mime_type,
        )

        assert calls == [], "enqueued before the transaction committed"
        await session.commit()

    assert len(calls) == 1, "expected exactly one enqueue, after commit"
    assert calls[0]["document_id"] == document_id


async def test_document_ingestion_task_sees_the_row_once_actually_enqueued(
    tenant_factory, tmp_path, monkeypatch
) -> None:
    """The literal "eager mode" check: the instant the (deferred,
    after-commit) enqueue call actually fires -- i.e. right after this
    transaction commits, never before -- runs the ingestion task's real
    body (`worker.ingestion.pipeline.run_ingestion`, the same function
    `worker/worker/tasks.py::ingest_document` calls; see
    `tests/test_ingestion_pipeline.py`'s own docstring for why this is
    "the Celery task's actual body") and confirms it finds the row --
    `run_ingestion` silently no-ops (leaves the document at `uploaded`
    forever) if it can't."""
    from worker.ingestion.pipeline import run_ingestion

    from app.services.retrieval.fakes import FakeEmbeddingProvider

    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    storage = LocalDiskStorage(str(tmp_path))

    ran_eagerly = False

    def _run_task_eagerly(
        *, tenant_id: uuid.UUID, document_id: uuid.UUID, storage_path: str, mime_type: str
    ) -> None:
        nonlocal ran_eagerly
        ran_eagerly = True
        # The real task (`worker.tasks.ingest_document`) opens its own
        # fresh session via `with_tenant_context` -- do the same here, a
        # session wholly independent of the one still open in this test
        # function, exactly the isolation a real Celery worker has.
        session_factory_inner = get_session_factory()

        async def _ingest() -> None:
            async with session_factory_inner() as inner_session:
                await set_tenant_context(inner_session, tenant_id)
                await run_ingestion(
                    inner_session,
                    tenant_id=tenant_id,
                    document_id=document_id,
                    storage_path=storage_path,
                    mime_type=mime_type,
                    storage=storage,
                    embedding_provider=FakeEmbeddingProvider(),
                )
                await inner_session.commit()

        # `enqueue_ingest_document` is called synchronously from inside
        # `run_after_commit`'s `after_commit` event listener (itself
        # invoked while this test's own `await session.commit()` is still
        # in flight, via SQLAlchemy's greenlet bridge) -- schedule the
        # async ingestion body onto the already-running event loop rather
        # than nesting a second `asyncio.run()` inside it.
        import asyncio as _asyncio

        _asyncio.get_running_loop().create_task(_ingest())

    monkeypatch.setattr(
        "app.services.ingestion.enqueue.enqueue_ingest_document", _run_task_eagerly
    )

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        document, _ = await create_document(
            session,
            storage,
            tenant_id=tenant_id,
            actor="test",
            filename="kyc.txt",
            data=TXT_SAMPLE,
        )
        document_id = document.id
        enqueue_ingest_document_after_commit(
            session,
            tenant_id=tenant_id,
            document_id=document.id,
            storage_path=document.storage_path,
            mime_type=document.mime_type,
        )
        await session.commit()

    assert ran_eagerly
    # Give the scheduled task a tick to actually run.
    await asyncio.sleep(0.2)

    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        refreshed = await session.get(Document, document_id)
        assert refreshed is not None
        # Saw the row and actually processed it -- never silently
        # stayed at "uploaded" (the no-op symptom of the pre-fix race).
        assert refreshed.status != DocumentStatus.uploaded, refreshed.status
