import uuid

import httpx

from app.agent.facts import fetch_facts
from app.db.session import get_session_factory, set_tenant_context


async def _import_and_enable(
    client: httpx.AsyncClient, headers: dict[str, str], port: int, token: str, tool_name: str
) -> None:
    await client.post(
        "/v1/tools/import",
        json={"url": f"http://localhost:{port}/openapi.json", "base_url": f"http://localhost:{port}"},
        headers=headers,
    )
    tools = (await client.get("/v1/tools", headers=headers)).json()
    tool = next(t for t in tools if t["name"] == tool_name)
    await client.patch(f"/v1/tools/{tool['id']}", json={"enabled": True}, headers=headers)
    await client.put(f"/v1/tools/{tool['id']}/secret", json={"value": token}, headers=headers)


async def test_kapda_create_refund_facts_and_fixture_ownership(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = mock_tenant_apis["kapda-co"]["port"]
    token = str(mock_tenant_apis["kapda-co"]["token"])
    await _import_and_enable(client, headers, port, token, "create_refund")
    await _import_and_enable(client, headers, port, token, "get_order")

    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        ctx = await fetch_facts(
            session,
            tenant_id,
            "kapda-co",
            "+91-98765-00001",
            "create_refund",
            {"order_id": "KC-1001", "amount_inr": 500, "reason": "torn"},
        )
    assert ctx.facts["order_delivered"] is True
    assert ctx.facts["within_days"] == 2
    assert ctx.owner_customer_ref == "+91-98765-00001"
    assert ctx.fact_error is None
    assert ctx.input_schema is not None


async def test_kapda_order_not_owned_by_this_customer(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = mock_tenant_apis["kapda-co"]["port"]
    token = str(mock_tenant_apis["kapda-co"]["token"])
    await _import_and_enable(client, headers, port, token, "get_order")

    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        ctx = await fetch_facts(
            session, tenant_id, "kapda-co", "+91-00000-00000", "get_order", {"order_id": "KC-1001"}
        )
    assert ctx.owner_customer_ref == "+91-98765-00001"
    assert ctx.owner_customer_ref != ctx.customer_ref


async def test_quicklend_loan_overdue_fact(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = mock_tenant_apis["quicklend"]["port"]
    token = str(mock_tenant_apis["quicklend"]["token"])
    await _import_and_enable(client, headers, port, token, "request_kyc_reupload_link")
    await _import_and_enable(client, headers, port, token, "get_loan")

    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        ctx = await fetch_facts(
            session,
            tenant_id,
            "quicklend",
            "+91-98765-00002",
            "request_kyc_reupload_link",
            {"loan_id": "QL-5002"},
        )
    assert ctx.facts["loan_not_overdue"] is False
    assert ctx.owner_customer_ref == "+91-98765-00002"


async def test_carefirst_update_appointment_owned_by_customer(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = mock_tenant_apis["carefirst-clinic"]["port"]
    token = str(mock_tenant_apis["carefirst-clinic"]["token"])
    await _import_and_enable(client, headers, port, token, "list_appointments")
    tools = (await client.get("/v1/tools", headers=headers)).json()
    update_tool = next(t for t in tools if t["name"] == "update_appointment")
    await client.patch(f"/v1/tools/{update_tool['id']}", json={"enabled": True}, headers=headers)
    await client.put(
        f"/v1/tools/{update_tool['id']}/secret", json={"value": token}, headers=headers
    )

    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        ctx = await fetch_facts(
            session,
            tenant_id,
            "carefirst-clinic",
            "+91-9000000001",
            "update_appointment",
            {"appointment_id": "APT-1", "status": "cancelled"},
        )
    assert ctx.owner_customer_ref == "+91-9000000001"
    assert ctx.facts["appointment_not_in_past"] is True
    assert ctx.fact_error is None


async def test_carefirst_update_appointment_not_found_for_customer_is_fact_error(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = mock_tenant_apis["carefirst-clinic"]["port"]
    token = str(mock_tenant_apis["carefirst-clinic"]["token"])
    await _import_and_enable(client, headers, port, token, "list_appointments")
    tools = (await client.get("/v1/tools", headers=headers)).json()
    update_tool = next(t for t in tools if t["name"] == "update_appointment")
    await client.patch(f"/v1/tools/{update_tool['id']}", json={"enabled": True}, headers=headers)
    await client.put(
        f"/v1/tools/{update_tool['id']}/secret", json={"value": token}, headers=headers
    )

    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        # APT-1 belongs to +91-9000000001, not this caller.
        ctx = await fetch_facts(
            session,
            tenant_id,
            "carefirst-clinic",
            "+91-9000000002",
            "update_appointment",
            {"appointment_id": "APT-1", "status": "cancelled"},
        )
    assert ctx.fact_error is not None


async def test_disabled_tool_has_no_input_schema(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    tenant_id = uuid.UUID(tenant["tenant_id"])
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        ctx = await fetch_facts(
            session, tenant_id, "kapda-co", "+91-98765-00001", "get_order", {"order_id": "KC-1001"}
        )
    assert ctx.input_schema is None
