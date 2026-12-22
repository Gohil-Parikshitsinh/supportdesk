"""Definition of Done: "With tenant A's key, reading tenant B's api_keys,
documents and conversations returns zero rows / 404."

Phase 0 only exposes api_keys over HTTP (see test_auth.py for the 404
case there); documents/conversations have no routers yet (later phases),
so this test proves the same isolation directly at the data-access layer
that those future routers will use: an AsyncSession scoped to tenant A via
set_tenant_context, exactly like the auth dependency does per-request.
"""

import uuid

from sqlalchemy import text

from app.db.session import get_owner_engine, get_session_factory, set_tenant_context


async def _insert_as_owner(tenant_id: uuid.UUID) -> None:
    engine = get_owner_engine()
    async with engine.connect() as conn:
        await conn.execute(
            text(
                "INSERT INTO api_keys (tenant_id, name, key_prefix, key_hash, scopes) "
                "VALUES (:tid, 'B key', 'sd_live_zzzz', :hash, '{admin}')"
            ),
            {"tid": str(tenant_id), "hash": f"hash-{tenant_id}"},
        )
        await conn.execute(
            text(
                "INSERT INTO documents (tenant_id, filename, mime_type, storage_path) "
                "VALUES (:tid, 'policy.pdf', 'application/pdf', 's3://x/policy.pdf')"
            ),
            {"tid": str(tenant_id)},
        )
        await conn.execute(
            text("INSERT INTO conversations (tenant_id, channel) VALUES (:tid, 'web')"),
            {"tid": str(tenant_id)},
        )
        await conn.commit()


async def test_tenant_a_cannot_read_tenant_b_rows(tenant_factory) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    await _insert_as_owner(uuid.UUID(tenant_b["tenant_id"]))

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, uuid.UUID(tenant_a["tenant_id"]))

        for table in ("api_keys", "documents", "conversations"):
            result = await session.execute(
                text(f"SELECT count(*) FROM {table} WHERE tenant_id = :tid"),
                {"tid": tenant_b["tenant_id"]},
            )
            assert result.scalar_one() == 0, f"{table} leaked tenant B rows to tenant A"

        # Tenant A does see its own row in each table.
        own_keys = await session.execute(text("SELECT count(*) FROM api_keys"))
        assert own_keys.scalar_one() == 1
