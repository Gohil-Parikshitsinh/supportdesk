import uuid

import httpx
import pytest

from app.db.session import get_session_factory, set_tenant_context
from app.services.tools.client import (
    ToolArgsInvalidError,
    ToolDisabledError,
    ToolNotFoundError,
    call_tool,
)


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


async def test_call_tool_succeeds_for_an_enabled_tool(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = mock_tenant_apis["kapda-co"]["port"]
    token = str(mock_tenant_apis["kapda-co"]["token"])
    await _import_and_enable(client, headers, port, token, "get_order")

    session_factory = get_session_factory()
    async with session_factory() as session:
        tenant_id = uuid.UUID(tenant["tenant_id"])
        await set_tenant_context(session, tenant_id)
        result = await call_tool(
            session, tenant_id=tenant_id, tool_name="get_order", args={"order_id": "KC-1001"}
        )
        assert result.status_code == 200
        assert result.body["order_id"] == "KC-1001"
        assert result.duration_ms >= 0


async def test_call_tool_refuses_a_disabled_tool(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = mock_tenant_apis["kapda-co"]["port"]
    await client.post(
        "/v1/tools/import",
        json={"url": f"http://localhost:{port}/openapi.json", "base_url": f"http://localhost:{port}"},
        headers=headers,
    )

    session_factory = get_session_factory()
    async with session_factory() as session:
        tenant_id = uuid.UUID(tenant["tenant_id"])
        await set_tenant_context(session, tenant_id)
        with pytest.raises(ToolDisabledError):
            await call_tool(
                session, tenant_id=tenant_id, tool_name="get_order", args={"order_id": "KC-1001"}
            )


async def test_call_tool_unknown_tool_name_raises(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    session_factory = get_session_factory()
    async with session_factory() as session:
        tenant_id = uuid.UUID(tenant["tenant_id"])
        await set_tenant_context(session, tenant_id)
        with pytest.raises(ToolNotFoundError):
            await call_tool(session, tenant_id=tenant_id, tool_name="does_not_exist", args={})


async def test_call_tool_validates_args_against_input_schema(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    port = mock_tenant_apis["kapda-co"]["port"]
    token = str(mock_tenant_apis["kapda-co"]["token"])
    await _import_and_enable(client, headers, port, token, "get_order")

    session_factory = get_session_factory()
    async with session_factory() as session:
        tenant_id = uuid.UUID(tenant["tenant_id"])
        await set_tenant_context(session, tenant_id)
        with pytest.raises(ToolArgsInvalidError):
            # Missing the required `order_id` arg.
            await call_tool(session, tenant_id=tenant_id, tool_name="get_order", args={})


async def test_call_tool_cannot_use_another_tenants_tool(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    headers_a = {"Authorization": f"Bearer {tenant_a['admin_key']}"}
    port = mock_tenant_apis["kapda-co"]["port"]
    token = str(mock_tenant_apis["kapda-co"]["token"])
    await _import_and_enable(client, headers_a, port, token, "get_order")

    session_factory = get_session_factory()
    async with session_factory() as session:
        tenant_b_id = uuid.UUID(tenant_b["tenant_id"])
        await set_tenant_context(session, tenant_b_id)
        with pytest.raises(ToolNotFoundError):
            await call_tool(
                session, tenant_id=tenant_b_id, tool_name="get_order", args={"order_id": "KC-1001"}
            )
