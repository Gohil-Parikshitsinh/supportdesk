"""Definition of Done: tenant A can never read or use tenant B's configs,
tools, secrets, or webhooks (Phase 2 features on top of Phase 0's RLS
foundation -- see docs/ARCHITECTURE.md's isolation model and
api/tests/test_tenant_isolation.py for the Phase 0 equivalent)."""

import uuid

import httpx
import pytest

from app.db.session import get_session_factory, set_tenant_context
from app.services.tools.client import ToolNotFoundError, call_tool

VALID_YAML = """
tenant: some-tenant
tone: friendly
languages: [en]
escalation:
  confidence_below: 0.5
"""


async def test_tenant_b_cannot_see_tenant_as_active_config(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    headers_a = {"Authorization": f"Bearer {tenant_a['admin_key']}"}
    headers_b = {"Authorization": f"Bearer {tenant_b['admin_key']}"}

    create_resp = await client.post("/v1/config", json={"yaml_text": VALID_YAML}, headers=headers_a)
    version = create_resp.json()["version"]
    await client.post(f"/v1/config/versions/{version}/activate", headers=headers_a)

    # B has no active config of its own -- not A's.
    b_active = await client.get("/v1/config", headers=headers_b)
    assert b_active.status_code == 404

    # B cannot fetch A's version by number either -- B's own version
    # numbering starts independently at 1, so "version 1" for B resolves
    # to nothing.
    b_version = await client.get("/v1/config/versions/1", headers=headers_b)
    assert b_version.status_code == 404
    b_versions_list = await client.get("/v1/config/versions", headers=headers_b)
    assert b_versions_list.json() == []


async def test_tenant_b_cannot_see_or_patch_tenant_as_tools(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    headers_a = {"Authorization": f"Bearer {tenant_a['admin_key']}"}
    headers_b = {"Authorization": f"Bearer {tenant_b['admin_key']}"}

    import json

    spec = {
        "openapi": "3.0.0",
        "info": {"title": "x", "version": "1.0"},
        "servers": [{"url": "http://example.test"}],
        "paths": {
            "/ping": {
                "get": {"operationId": "ping_op", "responses": {"200": {"description": "ok"}}}
            }
        },
    }
    await client.post("/v1/tools/import", json={"spec_text": json.dumps(spec)}, headers=headers_a)
    tool_id = (await client.get("/v1/tools", headers=headers_a)).json()[0]["id"]

    b_list = await client.get("/v1/tools", headers=headers_b)
    assert b_list.json() == []

    b_patch = await client.patch(f"/v1/tools/{tool_id}", json={"enabled": True}, headers=headers_b)
    assert b_patch.status_code == 404

    b_secret = await client.put(
        f"/v1/tools/{tool_id}/secret", json={"value": "steal-me"}, headers=headers_b
    )
    assert b_secret.status_code == 404


async def test_tenant_b_cannot_call_tenant_as_tool_by_name(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()

    import json

    headers_a = {"Authorization": f"Bearer {tenant_a['admin_key']}"}
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "x", "version": "1.0"},
        "servers": [{"url": "http://example.test"}],
        "paths": {
            "/ping": {
                "get": {
                    "operationId": "shared_name_tool",
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    await client.post("/v1/tools/import", json={"spec_text": json.dumps(spec)}, headers=headers_a)
    tool_id = (await client.get("/v1/tools", headers=headers_a)).json()[0]["id"]
    await client.patch(f"/v1/tools/{tool_id}", json={"enabled": True}, headers=headers_a)

    session_factory = get_session_factory()
    async with session_factory() as session:
        tenant_b_id = uuid.UUID(tenant_b["tenant_id"])
        await set_tenant_context(session, tenant_b_id)
        with pytest.raises(ToolNotFoundError):
            await call_tool(session, tenant_id=tenant_b_id, tool_name="shared_name_tool", args={})


async def test_tenant_b_cannot_see_or_test_tenant_as_webhook(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    headers_a = {"Authorization": f"Bearer {tenant_a['admin_key']}"}
    headers_b = {"Authorization": f"Bearer {tenant_b['admin_key']}"}

    create_resp = await client.post(
        "/v1/webhooks",
        json={"url": "http://example.test/hook", "events": ["*"], "enabled": True},
        headers=headers_a,
    )
    endpoint_id = create_resp.json()["id"]

    b_list = await client.get("/v1/webhooks", headers=headers_b)
    assert b_list.json() == []

    b_get = await client.get(f"/v1/webhooks/{endpoint_id}", headers=headers_b)
    assert b_get.status_code == 404

    b_test = await client.post(f"/v1/webhooks/{endpoint_id}/test", headers=headers_b)
    assert b_test.status_code == 404

    b_deliveries = await client.get(f"/v1/webhooks/{endpoint_id}/deliveries", headers=headers_b)
    assert b_deliveries.status_code == 404
