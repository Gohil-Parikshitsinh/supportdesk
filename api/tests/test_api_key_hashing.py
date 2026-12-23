"""Definition of Done: "Keys are stored only as hashes." """

import httpx
from sqlalchemy import text

from app.core.security import hash_api_key
from app.db.session import get_owner_engine


async def test_plaintext_key_never_stored(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    raw_key = tenant["admin_key"]

    engine = get_owner_engine()
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT key_hash FROM api_keys WHERE id = :id"),
            {"id": tenant["admin_key_id"]},
        )
        stored_hash = result.scalar_one()

        # The raw key never appears anywhere in the row.
        full_row = await conn.execute(
            text("SELECT * FROM api_keys WHERE id = :id"), {"id": tenant["admin_key_id"]}
        )
        row = full_row.mappings().one()
        for value in row.values():
            assert raw_key not in str(value)

    assert stored_hash == hash_api_key(raw_key)
    assert len(stored_hash) == 64  # sha256 hex digest
    assert stored_hash != raw_key
