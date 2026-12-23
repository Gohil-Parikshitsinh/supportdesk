"""`rollup_usage_daily` (worker/worker/usage_tasks.py): asserts its
cached numbers equal `get_usage_summary`'s own direct aggregation for the
same tenant/day -- the Definition of Done's "a daily rollup task in
Celery and tests that totals equal the raw events", without the live
`GET /v1/usage` endpoint ever depending on this cache (see
docs/DECISIONS.md P5-007).
"""

import json
import uuid
from datetime import UTC, date, datetime

from worker.usage_tasks import _rollup_usage_daily_body, cache_key_for

from app.core.redis import get_redis
from app.db.session import get_session_factory, set_tenant_context
from app.models.conversation import Conversation
from app.models.usage_event import UsageEvent
from app.usage.service import get_usage_summary

DAY = date(2025, 2, 1)


async def test_rollup_matches_the_live_aggregation(client, tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])

    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        conversation = Conversation(tenant_id=tenant_id, channel="widget")
        session.add(conversation)
        await session.flush()
        conversation.created_at = datetime(2025, 2, 1, 12, 0, tzinfo=UTC)
        session.add(
            UsageEvent(
                tenant_id=tenant_id, conversation_id=conversation.id,
                kind="llm_input_tokens", quantity=77,
                occurred_at=datetime(2025, 2, 1, 12, 5, tzinfo=UTC),
            )
        )
        await session.commit()
        # SET LOCAL app.tenant_id is transaction-scoped -- commit() just
        # ended that transaction, so it must be re-applied before the
        # next query or RLS silently returns zero rows (see
        # app/db/session.py::set_tenant_context's own docstring).
        await set_tenant_context(session, tenant_id)

        direct = await get_usage_summary(session, from_date=DAY, to_date=DAY)
        rolled_up = await _rollup_usage_daily_body(
            session, tenant_id=str(tenant_id), day=DAY.isoformat()
        )

    assert rolled_up["conversations"] == direct.daily[0].conversations == 1
    assert rolled_up["input_tokens"] == direct.daily[0].input_tokens == 77

    cached_raw = await get_redis().get(cache_key_for(str(tenant_id), DAY))
    assert cached_raw is not None
    assert json.loads(cached_raw) == rolled_up


async def test_rollup_for_a_day_with_no_activity_is_all_zero(client, tenant_factory) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        result = await _rollup_usage_daily_body(
            session, tenant_id=str(tenant_id), day="2025-03-01"
        )
    assert result == {
        "date": "2025-03-01",
        "conversations": 0,
        "resolved_by_bot": 0,
        "escalations": 0,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
    }
