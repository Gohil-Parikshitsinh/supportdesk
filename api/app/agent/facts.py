"""`fetch_facts()`: the one place in the agent that does real I/O to
build a `ValidationContext` for `app/agent/policy.py::validate()`. Keeps
the validator itself pure (see its own module docstring) by doing every
tenant-API read-only lookup (`get_order`, `get_loan`, `list_appointments`)
and ownership resolution here, up front, exactly once per proposed tool
call.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.integrations import call_tool
from app.agent.ownership import owning_customer_ref
from app.agent.policy import ValidationContext
from app.services.tools.client import (
    ToolArgsInvalidError,
    ToolCallError,
    ToolDisabledError,
    ToolNotFoundError,
)
from app.services.tools.service import get_tool_by_name

_FIXTURE_OWNED_TOOLS = {
    "get_order", "create_refund", "create_exchange",
    "get_loan", "get_emi_schedule", "request_kyc_reupload_link",
}


async def _safe_call(
    session: AsyncSession, tenant_id: uuid.UUID, tool_name: str, args: dict[str, Any]
) -> tuple[Any | None, str | None]:
    try:
        result = await call_tool(session, tenant_id, tool_name, args)
    except (ToolNotFoundError, ToolDisabledError, ToolArgsInvalidError, ToolCallError) as exc:
        return None, str(exc)
    if result.status_code >= 400:
        return None, f"{tool_name} returned HTTP {result.status_code}"
    return result.body, None


async def _order_facts(
    session: AsyncSession, tenant_id: uuid.UUID, args: dict[str, Any]
) -> tuple[dict[str, Any], str | None]:
    order_args = {"order_id": args.get("order_id")}
    body, error = await _safe_call(session, tenant_id, "get_order", order_args)
    if error is not None:
        return {}, error
    assert body is not None
    facts: dict[str, Any] = {"order_delivered": body.get("status") == "delivered"}
    delivered_at = body.get("delivered_at")
    if delivered_at:
        delivered_dt = datetime.fromisoformat(delivered_at)
        facts["within_days"] = (datetime.now(UTC) - delivered_dt).days
    return facts, None


async def _loan_facts(
    session: AsyncSession, tenant_id: uuid.UUID, args: dict[str, Any]
) -> tuple[dict[str, Any], str | None]:
    body, error = await _safe_call(session, tenant_id, "get_loan", {"loan_id": args.get("loan_id")})
    if error is not None:
        return {}, error
    assert body is not None
    return {"loan_not_overdue": body.get("status") != "overdue"}, None


async def _appointment_owner_and_facts(
    session: AsyncSession, tenant_id: uuid.UUID, customer_ref: str | None, args: dict[str, Any]
) -> tuple[str | None, dict[str, Any], str | None]:
    """Unlike kapda-co/quicklend, CareFirst's mock API *does* carry a real
    owner field (`Appointment.phone`) -- no fixture needed here. Looks the
    customer's own appointments up (`list_appointments(phone=customer_ref)`)
    and treats the target id being absent from that list as ambiguous
    (could be someone else's, could be a bad id) rather than a flat
    mismatch -- "anything ambiguous -> escalate" via `fact_error`."""
    body, error = await _safe_call(session, tenant_id, "list_appointments", {"phone": customer_ref})
    if error is not None:
        return None, {}, error
    appointments: list[dict[str, Any]] = body if isinstance(body, list) else []
    appointment_id = args.get("appointment_id")
    match = next((a for a in appointments if a.get("id") == appointment_id), None)
    if match is None:
        return None, {}, f"Appointment {appointment_id!r} not found for this customer"
    slot = match.get("slot")
    not_in_past = True
    if slot:
        not_in_past = datetime.fromisoformat(slot) > datetime.now(UTC)
    return customer_ref, {"appointment_not_in_past": not_in_past}, None


async def fetch_facts(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    tenant_slug: str,
    customer_ref: str | None,
    tool_name: str,
    args: dict[str, Any],
    *,
    identity_verified: bool = False,
) -> ValidationContext:
    tool = await get_tool_by_name(session, tool_name)
    input_schema = tool.input_schema if (tool is not None and tool.enabled) else None

    facts: dict[str, Any] = {}
    owner: str | None = None
    fact_error: str | None = None

    if tool_name in _FIXTURE_OWNED_TOOLS:
        owner = owning_customer_ref(tenant_slug, tool_name, args)

    if tool_name in ("create_refund", "create_exchange"):
        facts, fact_error = await _order_facts(session, tenant_id, args)
    elif tool_name == "request_kyc_reupload_link":
        facts, fact_error = await _loan_facts(session, tenant_id, args)
    elif tool_name == "list_appointments":
        phone = args.get("phone")
        owner = phone if isinstance(phone, str) else None
    elif tool_name in ("update_appointment", "cancel_appointment"):
        owner, facts, fact_error = await _appointment_owner_and_facts(
            session, tenant_id, customer_ref, args
        )

    return ValidationContext(
        customer_ref=customer_ref,
        facts=facts,
        input_schema=input_schema,
        owner_customer_ref=owner,
        fact_error=fact_error,
        identity_verified=identity_verified,
    )
