from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import set_tenant_context
from app.models.tenant import Tenant


async def create_tenant(session: AsyncSession, *, name: str, slug: str, plan: str) -> Tenant:
    """Creates a tenant and scopes the rest of this transaction to it.

    `tenants` has no tenant_id column and no RLS policy (it's the root
    entity, not tenant-owned -- see docs/ARCHITECTURE.md), so this insert
    is an ordinary app-role write, no elevated privilege needed. See
    docs/DECISIONS.md D-002.
    """
    tenant = Tenant(name=name, slug=slug, plan=plan)
    session.add(tenant)
    await session.flush()
    await set_tenant_context(session, tenant.id)
    return tenant


async def get_tenant_by_slug(session: AsyncSession, slug: str) -> Tenant | None:
    result = await session.execute(select(Tenant).where(Tenant.slug == slug))
    return result.scalar_one_or_none()
