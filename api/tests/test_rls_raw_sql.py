"""Definition of Done: "Raw SQL as the app role without app.tenant_id set
returns zero rows from tenant tables."
"""

from sqlalchemy import text

from app.db.session import get_owner_engine, get_session_factory

TENANT_TABLES = [
    "api_keys",
    "tenant_configs",
    "documents",
    "chunks",
    "tools",
    "conversations",
    "messages",
    "actions",
    "handoffs",
    "webhook_endpoints",
    "webhook_deliveries",
    "audit_log",
    "usage_events",
    "tenant_secrets",
]


async def test_app_role_with_no_tenant_context_sees_nothing(tenant_factory) -> None:
    # Seed at least one row via the owner role so an empty table isn't a
    # false positive for the assertion below.
    tenant = await tenant_factory()
    engine = get_owner_engine()
    async with engine.connect() as conn:
        await conn.execute(
            text(
                "INSERT INTO documents (tenant_id, filename, mime_type, storage_path) "
                "VALUES (:tid, 'f.pdf', 'application/pdf', 's3://x')"
            ),
            {"tid": tenant["tenant_id"]},
        )
        await conn.commit()

    # A brand new app-role session: nothing has called set_tenant_context.
    session_factory = get_session_factory()
    async with session_factory() as session:
        for table in TENANT_TABLES:
            result = await session.execute(text(f"SELECT count(*) FROM {table}"))
            assert result.scalar_one() == 0, f"{table} is readable with no app.tenant_id set"


async def test_no_context_stays_zero_rows_after_a_pooled_connection_was_used(
    tenant_factory,
) -> None:
    """Regression test for docs/DECISIONS.md D-005: a connection that
    previously had app.tenant_id set (and committed) must still behave as
    "no tenant context" -- zero rows, not an error -- the next time it's
    reused with no context set. SQLAlchemy's pool makes this reuse likely
    in practice, not just a theoretical case.
    """
    tenant = await tenant_factory()
    session_factory = get_session_factory()

    async with session_factory() as session:
        await session.execute(
            text("SELECT set_config('app.tenant_id', :tid, true)"),
            {"tid": tenant["tenant_id"]},
        )
        result = await session.execute(text("SELECT count(*) FROM api_keys"))
        assert result.scalar_one() == 1
        await session.commit()

    # A new session may or may not reuse the same physical connection
    # depending on pool state, but with a small pool and sequential tests
    # it very often does -- either way this must not raise and must
    # return zero rows.
    async with session_factory() as session:
        result = await session.execute(text("SELECT count(*) FROM api_keys"))
        assert result.scalar_one() == 0


async def test_app_role_cannot_bypass_rls_even_as_table_owner_would(tenant_factory) -> None:
    """Sanity check that FORCE ROW LEVEL SECURITY is actually set -- without
    it, a role matching the table owner would bypass RLS entirely. The app
    role is never the owner, but this also documents why supportdesk_owner
    needs BYPASSRLS for resolve_api_key() (docs/DECISIONS.md D-001): FORCE
    applies policies even to the owner.
    """
    engine = get_owner_engine()
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT relname FROM pg_class "
                "WHERE relname = ANY(:tables) AND relrowsecurity AND relforcerowsecurity"
            ),
            {"tables": TENANT_TABLES},
        )
        forced_tables = {row[0] for row in result}
    assert forced_tables == set(TENANT_TABLES)
