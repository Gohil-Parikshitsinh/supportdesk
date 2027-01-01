import httpx


async def _make_tenant_with_key(client: httpx.AsyncClient, tenant_factory) -> dict:
    tenant = await tenant_factory()
    tenant["headers"] = {"Authorization": f"Bearer {tenant['admin_key']}"}
    return tenant


async def test_import_from_url_against_kapda_mock(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await _make_tenant_with_key(client, tenant_factory)
    port = mock_tenant_apis["kapda-co"]["port"]

    resp = await client.post(
        "/v1/tools/import",
        json={
            "url": f"http://localhost:{port}/openapi.json",
            "base_url": f"http://localhost:{port}",
        },
        headers=tenant["headers"],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body["added"]) >= {"get_order", "create_refund", "create_exchange"}
    assert body["changed"] == []
    assert body["removed"] == []

    list_resp = await client.get("/v1/tools", headers=tenant["headers"])
    tools_by_name = {t["name"]: t for t in list_resp.json()}
    assert tools_by_name["get_order"]["enabled"] is False  # disabled by default
    assert tools_by_name["get_order"]["input_schema"]["properties"]["order_id"][
        "x-supportdesk-in"
    ] == "path"
    assert tools_by_name["create_refund"]["input_schema"]["properties"]["amount_inr"][
        "x-supportdesk-in"
    ] == "body"
    # Authorization/Idempotency-Key headers must never leak into the tool's
    # arg schema -- call_tool manages both itself.
    assert "authorization" not in tools_by_name["create_refund"]["input_schema"]["properties"]
    assert "Idempotency-Key" not in tools_by_name["create_refund"]["input_schema"]["properties"]


async def test_reimport_reports_added_then_no_changes(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await _make_tenant_with_key(client, tenant_factory)
    port = mock_tenant_apis["carefirst-clinic"]["port"]
    body = {"url": f"http://localhost:{port}/openapi.json", "base_url": f"http://localhost:{port}"}

    first = await client.post("/v1/tools/import", json=body, headers=tenant["headers"])
    assert set(first.json()["added"]) >= {
        "list_appointments",
        "create_appointment",
        "update_appointment",
        "cancel_appointment",
    }

    second = await client.post("/v1/tools/import", json=body, headers=tenant["headers"])
    assert second.json()["added"] == []
    assert second.json()["changed"] == []
    assert second.json()["removed"] == []


async def test_patch_enable_tool_and_set_secret(
    client: httpx.AsyncClient, tenant_factory, mock_tenant_apis
) -> None:
    tenant = await _make_tenant_with_key(client, tenant_factory)
    port = mock_tenant_apis["quicklend"]["port"]
    await client.post(
        "/v1/tools/import",
        json={"url": f"http://localhost:{port}/openapi.json", "base_url": f"http://localhost:{port}"},
        headers=tenant["headers"],
    )
    tools = (await client.get("/v1/tools", headers=tenant["headers"])).json()
    get_loan = next(t for t in tools if t["name"] == "get_loan")

    patch_resp = await client.patch(
        f"/v1/tools/{get_loan['id']}", json={"enabled": True}, headers=tenant["headers"]
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["enabled"] is True

    secret_resp = await client.put(
        f"/v1/tools/{get_loan['id']}/secret",
        json={"value": str(mock_tenant_apis["quicklend"]["token"])},
        headers=tenant["headers"],
    )
    assert secret_resp.status_code == 200
    expected_last_four = str(mock_tenant_apis["quicklend"]["token"])[-4:]
    assert secret_resp.json()["secret_last_four"] == expected_last_four

    # The secret value itself is never present anywhere in the response.
    assert str(mock_tenant_apis["quicklend"]["token"]) not in secret_resp.text

    listed = await client.get("/v1/tools", headers=tenant["headers"])
    assert str(mock_tenant_apis["quicklend"]["token"]) not in listed.text
    loan_entry = next(t for t in listed.json() if t["name"] == "get_loan")
    assert loan_entry["has_secret"] is True


async def test_import_rejects_url_pointing_at_a_private_host(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await _make_tenant_with_key(client, tenant_factory)
    resp = await client.post(
        "/v1/tools/import",
        json={"url": "http://169.254.169.254/latest/meta-data/"},
        headers=tenant["headers"],
    )
    assert resp.status_code == 422


async def test_import_rejects_spec_with_too_many_operations(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await _make_tenant_with_key(client, tenant_factory)
    paths = {
        f"/op{i}": {"get": {"operationId": f"op_{i}", "responses": {"200": {"description": "ok"}}}}
        for i in range(201)
    }
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "huge", "version": "1.0"},
        "servers": [{"url": "http://example.test"}],
        "paths": paths,
    }
    import json

    resp = await client.post(
        "/v1/tools/import", json={"spec_text": json.dumps(spec)}, headers=tenant["headers"]
    )
    assert resp.status_code == 422


async def test_import_skips_unsupported_operation_instead_of_failing_whole_import(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await _make_tenant_with_key(client, tenant_factory)
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "mixed", "version": "1.0"},
        "servers": [{"url": "http://example.test"}],
        "paths": {
            "/good": {
                "get": {"operationId": "good_op", "responses": {"200": {"description": "ok"}}}
            },
            "/multipart": {
                "post": {
                    "operationId": "upload_file",
                    "requestBody": {
                        "content": {"multipart/form-data": {"schema": {"type": "object"}}}
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            },
        },
    }
    import json

    resp = await client.post(
        "/v1/tools/import", json={"spec_text": json.dumps(spec)}, headers=tenant["headers"]
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "good_op" in body["added"]
    assert any(s["operation_id"] == "upload_file" for s in body["skipped"])
