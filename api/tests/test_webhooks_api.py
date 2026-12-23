import httpx


async def test_webhook_crud(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    create_resp = await client.post(
        "/v1/webhooks",
        json={"url": "http://example.test/hook", "events": ["action.executed"], "enabled": True},
        headers=headers,
    )
    assert create_resp.status_code == 201
    body = create_resp.json()
    assert body["secret"]
    endpoint_id = body["id"]

    list_resp = await client.get("/v1/webhooks", headers=headers)
    assert len(list_resp.json()) == 1
    assert "secret" not in list_resp.json()[0]

    patch_resp = await client.patch(
        f"/v1/webhooks/{endpoint_id}", json={"enabled": False}, headers=headers
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["enabled"] is False

    delete_resp = await client.delete(f"/v1/webhooks/{endpoint_id}", headers=headers)
    assert delete_resp.status_code == 204

    get_after_delete = await client.get(f"/v1/webhooks/{endpoint_id}", headers=headers)
    assert get_after_delete.status_code == 404


async def test_webhook_secret_is_never_returned_after_creation(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    create_resp = await client.post(
        "/v1/webhooks",
        json={"url": "http://example.test/hook", "events": ["*"], "enabled": True},
        headers=headers,
    )
    secret = create_resp.json()["secret"]
    endpoint_id = create_resp.json()["id"]

    get_resp = await client.get(f"/v1/webhooks/{endpoint_id}", headers=headers)
    assert secret not in get_resp.text

    list_resp = await client.get("/v1/webhooks", headers=headers)
    assert secret not in list_resp.text
