"""`VaultService` -- real Postgres (RLS-scoped), real Fernet encryption.
Tenant isolation is asserted directly here (not deferred to the
cross-tenant isolation suite alone), since the vault is one of the three
things this phase's "Guardrails & Fallbacks" section explicitly calls out
by name ("Never let one tenant see or act on another tenant's ...
vault entries").
"""

import asyncio
import uuid

import httpx

from app.guardrails.vault import VaultService, placeholder_for


def test_placeholder_for_shape() -> None:
    assert placeholder_for("phone_in", 1) == "<PHONE_IN_1>"
    assert placeholder_for("pan", 3) == "<PAN_3>"


async def test_same_value_gets_the_same_placeholder(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    vault = VaultService()

    p1 = await vault.get_or_create_placeholder(tenant_id, "phone_in", "9876543210")
    p2 = await vault.get_or_create_placeholder(tenant_id, "phone_in", "9876543210")
    assert p1 == p2 == "<PHONE_IN_1>"


async def test_different_values_get_increasing_placeholder_indices(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    vault = VaultService()

    p1 = await vault.get_or_create_placeholder(tenant_id, "phone_in", "9876543210")
    p2 = await vault.get_or_create_placeholder(tenant_id, "phone_in", "9999999999")
    p3 = await vault.get_or_create_placeholder(tenant_id, "phone_in", "8888888888")
    assert {p1, p2, p3} == {"<PHONE_IN_1>", "<PHONE_IN_2>", "<PHONE_IN_3>"}


async def test_different_pii_types_have_independent_numbering(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    vault = VaultService()

    phone = await vault.get_or_create_placeholder(tenant_id, "phone_in", "9876543210")
    pan = await vault.get_or_create_placeholder(tenant_id, "pan", "ABCDE1234F")
    assert phone == "<PHONE_IN_1>"
    assert pan == "<PAN_1>"


async def test_resolve_decrypts_the_real_value(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    vault = VaultService()

    placeholder = await vault.get_or_create_placeholder(tenant_id, "phone_in", "9876543210")
    resolved = await vault.resolve(tenant_id, placeholder)
    assert resolved == "9876543210"


async def test_resolve_unknown_placeholder_returns_none(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    vault = VaultService()
    assert await vault.resolve(tenant_id, "<PHONE_IN_999>") is None
    assert await vault.resolve(tenant_id, "not-a-placeholder") is None


async def test_vault_entries_are_isolated_per_tenant(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    tenant_a_id = uuid.UUID(tenant_a["tenant_id"])
    tenant_b_id = uuid.UUID(tenant_b["tenant_id"])
    vault = VaultService()

    placeholder_a = await vault.get_or_create_placeholder(tenant_a_id, "phone_in", "9876543210")
    # Tenant B vaulting the *same* raw value gets its own, independent
    # index 1 -- not tenant A's row, and tenant B can never resolve it.
    placeholder_b = await vault.get_or_create_placeholder(tenant_b_id, "phone_in", "9876543210")
    assert placeholder_a == placeholder_b == "<PHONE_IN_1>"

    assert await vault.resolve(tenant_a_id, placeholder_a) == "9876543210"
    assert await vault.resolve(tenant_b_id, placeholder_b) == "9876543210"

    # Cross-tenant resolution of a real row id is impossible to even
    # express through this interface (resolve() takes a placeholder, not
    # a row id) -- the real isolation guarantee is proven at the SQL
    # layer: tenant B's own session (RLS-scoped to tenant B) can never
    # see tenant A's vault_entries row at all.
    from sqlalchemy import select

    from app.db.session import get_session_factory, set_tenant_context
    from app.models.vault_entry import VaultEntry

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_b_id)
        result = await session.execute(select(VaultEntry))
        rows = result.scalars().all()
        assert all(row.tenant_id == tenant_b_id for row in rows)
        assert len(rows) == 1  # tenant B's own single row, not tenant A's too


async def test_concurrent_first_use_of_different_values_never_collides_or_fails(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    """W4A-006: real-Postgres concurrency test. `get_or_create_placeholder`
    used to read `COUNT(*)` and then insert `count + 1` with no locking --
    two concurrent *first uses* of two different raw values for the same
    (tenant, pii_type) could both read the same count and race to insert
    the same `placeholder_index`, tripping `uq_vault_entries_tenant_
    placeholder` in a way the existing IntegrityError recovery can't
    actually fix (it only re-reads by *this* request's own value_hash, so
    the loser of an index collision -- a genuinely new value -- finds
    nothing there and the exception propagates). Fires N real concurrent
    allocations (distinct asyncpg connections from the real pool, via
    `asyncio.gather` -- true DB-level concurrency, not a mock) for
    distinct values and asserts every one got a unique index with none
    failing."""
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])

    n = 12
    vaults = [VaultService() for _ in range(n)]
    results = await asyncio.gather(
        *(
            vaults[i].get_or_create_placeholder(tenant_id, "phone_in", f"concurrent-value-{i}")
            for i in range(n)
        )
    )

    assert len(set(results)) == n, f"expected {n} unique placeholders, got {results}"
    indices = {int(r.rsplit("_", 1)[1].rstrip(">")) for r in results}
    assert indices == set(range(1, n + 1))


async def test_vault_stores_ciphertext_not_plaintext(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    vault = VaultService()
    await vault.get_or_create_placeholder(tenant_id, "phone_in", "9876543210")

    from sqlalchemy import select

    from app.db.session import get_session_factory, set_tenant_context
    from app.models.vault_entry import VaultEntry

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        result = await session.execute(select(VaultEntry))
        row = result.scalars().one()
        assert "9876543210" not in row.ciphertext
        assert row.value_hash != "9876543210"
