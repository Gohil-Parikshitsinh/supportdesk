"""`get_usage_summary`: direct aggregation over `usage_events`/
`conversations`/`handoffs` for `GET /v1/usage` -- always the source of
truth the endpoint returns (see docs/DECISIONS.md P5-007 for why this
phase deliberately does *not* make the live endpoint read from the
Celery-rollup cache instead: a cache can only ever be a derived copy of
this query's own result, never a second, possibly-disagreeing source of
truth).

Relies on RLS alone to scope every table to the caller's tenant (same
convention `app/routers/conversations.py` already uses) -- the session
passed in must already have `set_tenant_context` applied (true for every
caller: the router's `get_db`/`get_current_auth` dependency chain, or the
Celery rollup task's own `with_tenant_context` decorator).
"""

from datetime import date

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class DailyUsage(BaseModel):
    date: date
    conversations: int
    resolved_by_bot: int
    escalations: int
    tool_calls: int
    input_tokens: int
    output_tokens: int


class UsageTotals(BaseModel):
    conversations: int
    resolved_by_bot: int
    escalations: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    resolution_rate: float


class UsageSummary(BaseModel):
    daily: list[DailyUsage]
    totals: UsageTotals


_QUERY = text(
    """
    WITH days AS (
        SELECT generate_series(
            CAST(:from_date AS date), CAST(:to_date AS date), interval '1 day'
        )::date AS day
    ),
    conv AS (
        SELECT id, created_at::date AS day
        FROM conversations
        WHERE created_at::date BETWEEN :from_date AND :to_date
    ),
    conv_counts AS (
        SELECT
            conv.day,
            count(*) AS conversations,
            count(*) FILTER (
                WHERE NOT EXISTS (SELECT 1 FROM handoffs h WHERE h.conversation_id = conv.id)
            ) AS resolved_by_bot
        FROM conv
        GROUP BY conv.day
    ),
    handoff_counts AS (
        SELECT created_at::date AS day, count(*) AS escalations
        FROM handoffs
        WHERE created_at::date BETWEEN :from_date AND :to_date
        GROUP BY created_at::date
    ),
    usage_counts AS (
        SELECT
            occurred_at::date AS day,
            sum(quantity) FILTER (WHERE kind = 'tool_call') AS tool_calls,
            sum(quantity) FILTER (WHERE kind = 'llm_input_tokens') AS input_tokens,
            sum(quantity) FILTER (WHERE kind = 'llm_output_tokens') AS output_tokens
        FROM usage_events
        WHERE occurred_at::date BETWEEN :from_date AND :to_date
        GROUP BY occurred_at::date
    )
    SELECT
        days.day AS day,
        COALESCE(conv_counts.conversations, 0) AS conversations,
        COALESCE(conv_counts.resolved_by_bot, 0) AS resolved_by_bot,
        COALESCE(handoff_counts.escalations, 0) AS escalations,
        COALESCE(usage_counts.tool_calls, 0) AS tool_calls,
        COALESCE(usage_counts.input_tokens, 0) AS input_tokens,
        COALESCE(usage_counts.output_tokens, 0) AS output_tokens
    FROM days
    LEFT JOIN conv_counts ON conv_counts.day = days.day
    LEFT JOIN handoff_counts ON handoff_counts.day = days.day
    LEFT JOIN usage_counts ON usage_counts.day = days.day
    ORDER BY days.day
    """
)


async def get_usage_summary(
    session: AsyncSession, *, from_date: date, to_date: date
) -> UsageSummary:
    result = await session.execute(_QUERY, {"from_date": from_date, "to_date": to_date})
    rows = result.mappings().all()

    daily = [
        DailyUsage(
            date=row["day"],
            conversations=row["conversations"],
            resolved_by_bot=row["resolved_by_bot"],
            escalations=row["escalations"],
            tool_calls=row["tool_calls"],
            input_tokens=row["input_tokens"],
            output_tokens=row["output_tokens"],
        )
        for row in rows
    ]

    conversations = sum(d.conversations for d in daily)
    resolved_by_bot = sum(d.resolved_by_bot for d in daily)
    escalations = sum(d.escalations for d in daily)
    tool_calls = sum(d.tool_calls for d in daily)
    input_tokens = sum(d.input_tokens for d in daily)
    output_tokens = sum(d.output_tokens for d in daily)
    resolution_rate = (resolved_by_bot / conversations) if conversations else 0.0

    totals = UsageTotals(
        conversations=conversations,
        resolved_by_bot=resolved_by_bot,
        escalations=escalations,
        tool_calls=tool_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        resolution_rate=resolution_rate,
    )
    return UsageSummary(daily=daily, totals=totals)
