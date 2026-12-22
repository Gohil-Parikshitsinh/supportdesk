"""Regression coverage for docs/DECISIONS.md P4-010: the checkpoint-schema
self-deadlock.

`ensure_checkpointer_schema()` (app/agent/checkpointer.py) runs
`AsyncPostgresSaver.setup()`, which issues `CREATE INDEX CONCURRENTLY IF
NOT EXISTS` -- a DDL statement that, per Postgres's own concurrent-index
protocol, blocks until *every other* transaction already open anywhere in
the database finishes. If this ever runs lazily, for the first time,
*inside* a request that itself already holds an open transaction (e.g.
`set_tenant_context()`'s session, still open because the request hasn't
returned), it waits on that very transaction forever -- a genuine
self-deadlock, reproduced 100% of the time against a freshly created
database that had never had a chat turn run against it (migrated with
Alembic, which does not manage these LangGraph-owned tables).

The fix (conftest.py's session-scoped `_warm_checkpointer_schema_before_suite`
fixture) calls `ensure_checkpointer_schema()` once, before any test in the
suite gets a chance to open a request-level transaction -- mirroring what
`app/main.py`'s FastAPI lifespan hook already does for the real process.
By the time any test's body runs, the checkpoint tables already exist and
the lazy call still present in `checkpointer_for_turn()` (kept as a
belt-and-braces fallback) is a guaranteed no-op (`_schema_ready` is
already `True`).

A *true* "drop the tables and run a chat turn against a genuinely fresh
database" reproduction cannot safely be done *inside* a single pytest
test without either (a) actually reintroducing the deadlock this bug
describes for the duration of that one test (resetting `_schema_ready` to
`False` and dropping the tables mid-suite, then issuing a real request,
races exactly the same way the production bug did, hanging this very
test and the worker running it), or (b) tearing down and rebuilding the
whole engine/session fixture graph pytest already owns for just one test
-- both out of scope for a single targeted regression test. The actual
"genuinely fresh database" reproduction is run manually once per
verification pass (`DROP DATABASE` + recreate + `alembic upgrade head` +
the full suite) -- see docs/DECISIONS.md P4-010 for that run's real
output. What the two tests below assert instead, cheaply and on every
run: the precondition the fix relies on actually holds (schema already
set up before any test body starts), and a real chat turn -- which is
exactly what triggers the lazy path if the precondition were ever
violated -- completes well within a generous bound rather than hanging.
"""

import asyncio
import re

import httpx
from sqlalchemy import text

from app.agent import checkpointer
from app.contracts.testing import FakeLLM, FakeLLMRule
from app.db.session import get_owner_engine


async def test_checkpointer_schema_already_set_up_before_this_test_runs() -> None:
    """Documents and asserts the precondition the fix relies on: by the
    time ANY test's body starts, `ensure_checkpointer_schema()` has
    already run (via conftest.py's session-scoped fixture), so the
    checkpoint tables already exist and the module's readiness flag is
    already set -- no test can be the one that triggers the lazy,
    mid-request path for the first time ever against this database.
    """
    assert checkpointer._schema_ready is True

    engine = get_owner_engine()
    async with engine.connect() as conn:
        for table in checkpointer._CHECKPOINT_TABLES:
            result = await conn.execute(text("SELECT to_regclass(:name)"), {"name": table})
            assert result.scalar() is not None, f"checkpoint table {table!r} should already exist"


async def test_chat_turn_completes_without_hanging(
    client: httpx.AsyncClient, tenant_factory, fake_llm: FakeLLM
) -> None:
    """A real chat turn -- the exact code path (`run_turn` ->
    `checkpointer_for_turn()` -> `ensure_checkpointer_schema()`) that
    deadlocked when the schema setup only ran lazily, mid-request,
    against a never-before-used database. Bounded by a generous timeout
    so that if this ever regresses (e.g. the session-scoped warmup
    fixture is removed or stops running before the first request), this
    test fails fast with a clear `TimeoutError` instead of hanging this
    test, the rest of the suite, and CI until the job-level timeout.
    """
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    fake_llm.rules = [
        FakeLLMRule(pattern=re.compile(r"\[\[ROUTE\]\]", re.S), parsed={"intent": "small_talk"}),
        FakeLLMRule(
            pattern=re.compile(r"\[\[PLAN\]\]", re.S), text="Hi there!", parsed={"confidence": 0.9}
        ),
    ]

    resp = await asyncio.wait_for(
        client.post(
            "/v1/chat/messages",
            json={"text": "hello", "client_msg_id": "schema-warmup-regression-1"},
            headers=headers,
        ),
        timeout=15,
    )
    assert resp.status_code == 200, resp.text
