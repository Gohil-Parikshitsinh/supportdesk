import httpx


async def test_valid_key_works(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    resp = await client.get("/v1/me", headers={"Authorization": f"Bearer {tenant['admin_key']}"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == tenant["tenant_id"]
    assert body["scopes"] == ["admin"]


async def test_missing_auth_header_is_401(client: httpx.AsyncClient) -> None:
    resp = await client.get("/v1/me")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"


async def test_invalid_key_is_401(client: httpx.AsyncClient) -> None:
    resp = await client.get("/v1/me", headers={"Authorization": "Bearer sd_live_not_a_real_key"})
    assert resp.status_code == 401


async def test_revoked_key_is_401(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    revoke_resp = await client.delete(f"/v1/api-keys/{tenant['admin_key_id']}", headers=headers)
    assert revoke_resp.status_code == 204

    resp = await client.get("/v1/me", headers=headers)
    assert resp.status_code == 401
    assert "revoked" in resp.json()["error"]["message"].lower()


async def test_widget_key_on_admin_endpoint_is_403(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    admin_headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    create_resp = await client.post(
        "/v1/api-keys", json={"name": "widget", "admin": False}, headers=admin_headers
    )
    assert create_resp.status_code == 201
    widget_key = create_resp.json()["key"]
    assert widget_key.startswith("sd_pub_")

    widget_headers = {"Authorization": f"Bearer {widget_key}"}
    resp = await client.post(
        "/v1/api-keys", json={"name": "x", "admin": False}, headers=widget_headers
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden"

    # A widget key still passes non-admin endpoints.
    me_resp = await client.get("/v1/me", headers=widget_headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["scopes"] == ["widget"]


async def test_admin_tenants_requires_platform_token(client: httpx.AsyncClient) -> None:
    resp = await client.post(
        "/v1/admin/tenants", json={"name": "X", "slug": "nope-no-token"}
    )
    assert resp.status_code == 401

    resp = await client.post(
        "/v1/admin/tenants",
        json={"name": "X", "slug": "nope-wrong-token"},
        headers={"Authorization": "Bearer totally-wrong"},
    )
    assert resp.status_code == 401
