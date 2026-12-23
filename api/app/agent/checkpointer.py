"""LangGraph Postgres checkpointing. See docs/DECISIONS.md P4-003 for why
these tables sit outside the RLS tenant-isolation scheme, and
docs/ARCHITECTURE.md "Phase 4: Agent core" for the thread_id convention
(always a `conversations.id`).

`ensure_checkpointer_schema()` runs the library's own idempotent
`CREATE TABLE IF NOT EXISTS` migration (as the owner role, which has
CREATE) and then grants the unprivileged app role exactly the DML it
needs. The real process warms this once at startup, via `app/main.py`'s
FastAPI lifespan hook, before it ever accepts a request -- not lazily
inside a turn, since the DDL this issues (`CREATE INDEX CONCURRENTLY`)
deadlocks against any already-open transaction, including the very
request that would trigger it (see docs/DECISIONS.md P4-009/P4-010). The
call here stays as an idempotent fallback (checked via `_schema_ready`)
for anything that doesn't go through that lifespan -- in practice only
`tests/conftest.py`'s session-scoped warmup fixture, which calls it
directly, before any test's own transaction can open.

No connection pool: `checkpointer_for_turn()` opens one dedicated
`AsyncConnection` per turn (closed when the `async with` block that
built the graph exits) rather than sharing one across concurrent
requests, which `AsyncPostgresSaver` itself is not safe to do. Fine for
this project's traffic; a production deployment would put a
`psycopg_pool.AsyncConnectionPool` behind the same function.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from app.core.config import get_settings

APP_ROLE = "supportdesk_app"
_CHECKPOINT_TABLES = (
    "checkpoints", "checkpoint_writes", "checkpoint_blobs", "checkpoint_migrations",
)

_schema_ready = False
_schema_lock = asyncio.Lock()


def _to_psycopg_dsn(sqlalchemy_url: str) -> str:
    """"postgresql+asyncpg://..." -> "postgresql://..." -- psycopg uses
    the plain scheme, asyncpg's URL carries a dialect suffix SQLAlchemy
    needs but psycopg doesn't understand."""
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def ensure_checkpointer_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    async with _schema_lock:
        if _schema_ready:
            return
        owner_dsn = _to_psycopg_dsn(get_settings().database_owner_url)
        async with AsyncPostgresSaver.from_conn_string(owner_dsn) as saver:
            await saver.setup()
            conn = saver.conn
            assert isinstance(conn, AsyncConnection)  # from_conn_string never uses a pool
            async with conn.cursor() as cur:
                for table in _CHECKPOINT_TABLES:
                    await cur.execute(
                        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}"  # noqa: S608
                    )
        _schema_ready = True


@asynccontextmanager
async def checkpointer_for_turn() -> AsyncIterator[AsyncPostgresSaver]:
    await ensure_checkpointer_schema()
    app_dsn = _to_psycopg_dsn(get_settings().database_url)
    async with await AsyncConnection.connect(
        app_dsn, autocommit=True, prepare_threshold=0, row_factory=dict_row
    ) as conn:
        yield AsyncPostgresSaver(conn=conn)
