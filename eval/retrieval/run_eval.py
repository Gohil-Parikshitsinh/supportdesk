"""Runs eval/retrieval/questions.yaml against a real Postgres: creates a
fresh tenant per demo tenant slug, ingests that tenant's seed/docs/
files through the real parse/chunk/embed/insert pipeline, then calls
app.services.retrieval.service.search() for every question and reports
recall@4 and MRR.

Model selection: by default this uses FakeEmbeddingProvider/FakeReranker
(api/app/services/retrieval/fakes.py) and labels the report accordingly.
Set EVAL_USE_REAL_MODELS=true to attempt the real
BAAI/bge-m3/BAAI/bge-reranker-v2-m3 models instead -- in this sandbox
that download fails (huggingface.co isn't reachable; see
docs/DECISIONS.md P1-001), so the report honestly falls back to the
fakes and says so, rather than silently reporting fake numbers as real
ones. Run via `make eval-retrieval` (`cd api && uv run python
../eval/retrieval/run_eval.py`, so it shares api/.env's DATABASE_URL).
"""

import asyncio
import os
import pathlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import yaml
from worker.ingestion.pipeline import run_ingestion

from app.db.session import get_session_factory, set_tenant_context
from app.services.retrieval.fakes import FakeEmbeddingProvider, FakeReranker
from app.services.retrieval.providers import EmbeddingProvider, Reranker
from app.services.retrieval.service import search
from app.services.tenants import create_tenant

EVAL_ROOT = pathlib.Path(__file__).resolve().parent
QUESTIONS_PATH = EVAL_ROOT / "questions.yaml"
REPORT_PATH = EVAL_ROOT / "report.md"
SEED_DOCS_ROOT = EVAL_ROOT.parent.parent / "seed" / "docs"

MIME_BY_EXTENSION = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".html": "text/html",
    ".md": "text/markdown",
    ".txt": "text/plain",
}

TOP_K = 8
RERANK_TOP_N = 4


@dataclass
class QuestionResult:
    id: str
    tenant: str
    language: str
    query: str
    expected_document: str
    expected_section_contains: str
    hit: bool
    rank: int | None
    top_label: str | None
    top_document: str | None


@dataclass
class EvalRun:
    using_real_models: bool
    real_model_error: str | None = None
    results: list[QuestionResult] = field(default_factory=list)


def _load_questions() -> list[dict]:
    data = yaml.safe_load(QUESTIONS_PATH.read_text())
    return data["questions"]


def _select_providers() -> tuple[EmbeddingProvider, Reranker, bool, str | None]:
    if os.environ.get("EVAL_USE_REAL_MODELS", "").lower() not in ("1", "true", "yes"):
        return FakeEmbeddingProvider(), FakeReranker(), False, None

    try:
        from worker.ml.embedding import Bgem3EmbeddingProvider
        from worker.ml.reranker import BgeRerankerV2M3

        return Bgem3EmbeddingProvider(), BgeRerankerV2M3(), True, None
    except Exception as exc:  # pragma: no cover - sandbox-dependent
        return FakeEmbeddingProvider(), FakeReranker(), False, str(exc)


async def _create_eval_tenant(slug: str, run_id: str) -> uuid.UUID:
    session_factory = get_session_factory()
    async with session_factory() as session:
        tenant = await create_tenant(
            session, name=f"Eval {slug}", slug=f"eval-{slug}-{run_id}", plan="trial"
        )
        await session.commit()
        return tenant.id


async def _insert_uploaded_document(
    session_factory, *, tenant_id: uuid.UUID, filename: str, mime_type: str
) -> uuid.UUID:
    """Minimal standalone equivalent of api/app/services/documents/service.py's
    create_document, without the HTTP/Storage-coupling that function has --
    this script ingests directly, not through POST /v1/documents."""
    from app.models.document import Document, DocumentStatus

    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        document = Document(
            tenant_id=tenant_id,
            filename=filename,
            mime_type=mime_type,
            storage_path="",
            status=DocumentStatus.uploaded,
        )
        session.add(document)
        await session.flush()
        await session.commit()
        return document.id


async def _ingest_seed_docs(
    tenant_id: uuid.UUID,
    slug: str,
    embedding_provider: EmbeddingProvider,
    storage_dir: pathlib.Path,
) -> list[str]:
    from app.services.documents.storage import LocalDiskStorage

    doc_dir = SEED_DOCS_ROOT / slug
    storage = LocalDiskStorage(str(storage_dir))
    session_factory = get_session_factory()
    failures = []

    for path in sorted(doc_dir.iterdir()):
        if not path.is_file():
            continue
        mime_type = MIME_BY_EXTENSION[path.suffix]
        document_id = await _insert_uploaded_document(
            session_factory,
            tenant_id=tenant_id,
            filename=path.name,
            mime_type=mime_type,
        )
        storage_path = await storage.save(
            tenant_id=tenant_id,
            document_id=document_id,
            filename=path.name,
            data=path.read_bytes(),
        )
        async with session_factory() as session:
            await set_tenant_context(session, tenant_id)
            await run_ingestion(
                session,
                tenant_id=tenant_id,
                document_id=document_id,
                storage_path=storage_path,
                mime_type=mime_type,
                storage=storage,
                embedding_provider=embedding_provider,
            )
            await session.commit()

            from app.models.document import Document, DocumentStatus

            # D-005: app.tenant_id reverts to '' once this transaction
            # committed (SET LOCAL is transaction-scoped) -- re-set it
            # before the verification read below, or RLS fail-closes to
            # zero rows and this looks like ingestion silently failed
            # when it didn't.
            await set_tenant_context(session, tenant_id)
            document = await session.get(Document, document_id)
            status = document.status if document else "missing"
            if document is None or document.status != DocumentStatus.ready:
                failures.append(f"{slug}/{path.name}: status={status}")

    return failures


async def _run() -> EvalRun:
    import tempfile

    questions = _load_questions()
    embedding_provider, reranker, using_real_models, real_model_error = _select_providers()

    tenant_ids: dict[str, uuid.UUID] = {}
    run_id = uuid.uuid4().hex[:8]
    ingestion_failures: list[str] = []

    with tempfile.TemporaryDirectory(prefix="supportdesk-eval-") as storage_dir:
        storage_path = pathlib.Path(storage_dir)
        slugs = sorted({q["tenant"] for q in questions})
        for slug in slugs:
            tenant_id = await _create_eval_tenant(slug, run_id)
            tenant_ids[slug] = tenant_id
            ingestion_failures.extend(
                await _ingest_seed_docs(tenant_id, slug, embedding_provider, storage_path)
            )

        run = EvalRun(using_real_models=using_real_models, real_model_error=real_model_error)
        if ingestion_failures:
            run.real_model_error = (run.real_model_error or "") + (
                "; ingestion failures: " + "; ".join(ingestion_failures)
            )

        session_factory = get_session_factory()
        for q in questions:
            tenant_id = tenant_ids[q["tenant"]]
            results = await search(
                tenant_id,
                q["query"],
                top_k=TOP_K,
                rerank_top_n=RERANK_TOP_N,
                embedding_provider=embedding_provider,
                reranker=reranker,
                session_factory=session_factory,
            )
            rank = None
            for i, r in enumerate(results, start=1):
                if r.filename == q["expected_document"]:
                    rank = i
                    break
            top = results[0] if results else None
            run.results.append(
                QuestionResult(
                    id=q["id"],
                    tenant=q["tenant"],
                    language=q.get("language", "en"),
                    query=q["query"],
                    expected_document=q["expected_document"],
                    expected_section_contains=q.get("expected_section_contains", ""),
                    hit=rank is not None,
                    rank=rank,
                    top_label=(
                        f"{top.filename} ({top.section or 'no section'})" if top else None
                    ),
                    top_document=top.filename if top else None,
                )
            )

    return run


def _write_report(run: EvalRun) -> None:
    n = len(run.results)
    recall_at_4 = sum(1 for r in run.results if r.hit) / n if n else 0.0
    mrr = sum((1.0 / r.rank) for r in run.results if r.rank) / n if n else 0.0

    lines = []
    lines.append("# Phase 1 Retrieval Evaluation Report")
    lines.append("")
    lines.append(f"Generated: {datetime.now(UTC).isoformat()}")
    lines.append("")
    if run.using_real_models:
        lines.append(
            "**Models: REAL** -- BAAI/bge-m3 (embeddings) + BAAI/bge-reranker-v2-m3 "
            "(reranker), loaded via sentence-transformers."
        )
    else:
        lines.append(
            "**Models: FAKE** (`FakeEmbeddingProvider`/`FakeReranker`, "
            "`api/app/services/retrieval/fakes.py`) -- **these are not real-model "
            "numbers.** This sandbox's network policy blocks `huggingface.co`, so "
            "`BAAI/bge-m3`/`BAAI/bge-reranker-v2-m3` cannot be downloaded here; see "
            "docs/DECISIONS.md P1-001 for the exact error. The numbers below measure "
            "the hybrid retrieval *pipeline* (lexical FTS + pgvector fusion + "
            "rerank-interface wiring) end-to-end against real seed documents and real "
            "Postgres, but the embedding/rerank *quality* is from the deterministic "
            "hashing-trick/token-overlap fakes, not the real models. Set "
            "`EVAL_USE_REAL_MODELS=true` to attempt the real models in an environment "
            "that can reach Hugging Face."
        )
        if run.real_model_error:
            lines.append("")
            lines.append(f"Detail: `{run.real_model_error}`")
    lines.append("")
    lines.append(f"- **Recall@4**: {recall_at_4:.2%} ({sum(1 for r in run.results if r.hit)}/{n})")
    lines.append(f"- **MRR**: {mrr:.3f}")
    lines.append("")
    lines.append("## Per-question results")
    lines.append("")
    lines.append("| ID | Tenant | Lang | Query | Expected doc | Hit | Rank | Top result |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for r in run.results:
        lines.append(
            f"| {r.id} | {r.tenant} | {r.language} | {r.query} | {r.expected_document} | "
            f"{'yes' if r.hit else 'no'} | {r.rank or '-'} | {r.top_label or '-'} |"
        )
    lines.append("")

    misses = [r for r in run.results if not r.hit][:5]
    lines.append("## Worst questions (misses)")
    lines.append("")
    if not misses:
        lines.append("None -- every question found its expected document in the top 4.")
    else:
        for r in misses:
            lines.append(
                f"- **{r.id}** ({r.language}) \"{r.query}\" -- expected "
                f"`{r.expected_document}` (section containing "
                f"\"{r.expected_section_contains}\"), got top result "
                f"`{r.top_label or 'no results'}`."
            )
    lines.append("")

    REPORT_PATH.write_text("\n".join(lines) + "\n")
    print(f"Wrote {REPORT_PATH}")
    print(f"recall@4={recall_at_4:.2%} mrr={mrr:.3f} using_real_models={run.using_real_models}")


def main() -> None:
    run = asyncio.run(_run())
    _write_report(run)


if __name__ == "__main__":
    main()
