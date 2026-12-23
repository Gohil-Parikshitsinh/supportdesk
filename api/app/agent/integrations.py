"""Adapters over the real Phase 1/2 functions, each matching exactly the
simplified signature docs/CONTRACTS.md "Phase 4 interfaces" promises --
see docs/DECISIONS.md P4-001 for why the real ones differ (a `session`
parameter, `ActiveConfig` instead of the ORM model, `data` instead of
`payload`, no caller-supplied idempotency key). Every other agent module
calls through here, never Phase 1/2's services directly, so a future
Phase 1/2 signature change only needs a fix in this one file.
"""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.retrieval import RetrievedChunk
from app.services.config.service import ActiveConfig
from app.services.config.service import get_active_config as _get_active_config
from app.services.retrieval.factory import get_embedding_provider, get_reranker
from app.services.retrieval.service import search as _search
from app.services.tools.client import ToolResult
from app.services.tools.client import call_tool as _call_tool
from app.services.webhooks.service import emit_event as _emit_event


async def search(
    tenant_id: uuid.UUID, query: str, top_k: int, rerank_top_n: int
) -> list[RetrievedChunk]:
    return await _search(
        tenant_id,
        query,
        top_k=top_k,
        rerank_top_n=rerank_top_n,
        embedding_provider=get_embedding_provider(),
        reranker=get_reranker(),
    )


async def get_active_config(session: AsyncSession, tenant_id: uuid.UUID) -> ActiveConfig | None:
    return await _get_active_config(session, tenant_id)


async def call_tool(
    session: AsyncSession, tenant_id: uuid.UUID, tool_name: str, args: dict[str, Any]
) -> ToolResult:
    return await _call_tool(session, tenant_id=tenant_id, tool_name=tool_name, args=args)


async def emit_event(
    session: AsyncSession, tenant_id: uuid.UUID, event: str, payload: dict[str, Any]
) -> None:
    await _emit_event(session, tenant_id=tenant_id, event=event, data=payload)
