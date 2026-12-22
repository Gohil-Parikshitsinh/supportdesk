"""Phase 0 contains no real task implementations (ingestion, retrieval and
webhook delivery are later phases -- see docs/CONTRACTS.md for the payload
shapes already defined for them). `ping` exists only to prove the Celery
app, Redis broker, and with_tenant_context helper work end-to-end under
real RLS.
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from worker.celery_app import celery_app
from worker.tenant_context import with_tenant_context


@celery_app.task(name="supportdesk.ping")  # type: ignore[untyped-decorator]  # celery has no stubs
@with_tenant_context
async def ping(session: AsyncSession, *, tenant_id: str) -> dict[str, Any]:
    result = await session.execute(text("SELECT count(*) FROM conversations"))
    count: int = result.scalar_one()
    return {"tenant_id": str(tenant_id), "conversation_count": count}
