import httpx

VALID_YAML = """
tenant: kapda-co
tone: friendly, concise
languages: [en]
escalation:
  confidence_below: 0.6
"""

INVALID_YAML = """
tenant: kapda-co
tone: friendly
languages: [en]
actions:
  initiate_refund:
    allowed: true
    max_amount_inr: -5
escalation:
  confidence_below: 0.6
"""


async def test_validate_endpoint_is_a_dry_run(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    resp = await client.post("/v1/config/validate", json={"yaml_text": VALID_YAML}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["valid"] is True

    # Still no versions exist -- validate never writes.
    versions_resp = await client.get("/v1/config/versions", headers=headers)
    assert versions_resp.json() == []


async def test_validate_endpoint_reports_errors_with_line_numbers(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    resp = await client.post(
        "/v1/config/validate", json={"yaml_text": INVALID_YAML}, headers=headers
    )
    body = resp.json()
    assert body["valid"] is False
    amount_errors = [
        e for e in body["errors"] if e["path"] == "actions.initiate_refund.max_amount_inr"
    ]
    assert len(amount_errors) == 1
    assert amount_errors[0]["line"] == 8


async def test_create_invalid_config_returns_422_with_errors(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    resp = await client.post("/v1/config", json={"yaml_text": INVALID_YAML}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"
    assert resp.json()["error"]["details"]["errors"]


async def test_create_version_activate_and_rollback(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    v1 = await client.post("/v1/config", json={"yaml_text": VALID_YAML}, headers=headers)
    assert v1.status_code == 201
    assert v1.json()["version"] == 1
    assert v1.json()["is_active"] is False

    yaml_v2 = VALID_YAML.replace("confidence_below: 0.6", "confidence_below: 0.4")
    v2 = await client.post("/v1/config", json={"yaml_text": yaml_v2}, headers=headers)
    assert v2.status_code == 201
    assert v2.json()["version"] == 2

    # No active config yet.
    active_before = await client.get("/v1/config", headers=headers)
    assert active_before.status_code == 404

    activate_v2 = await client.post("/v1/config/versions/2/activate", headers=headers)
    assert activate_v2.status_code == 200
    assert activate_v2.json()["is_active"] is True
    assert activate_v2.json()["version"] == 2

    active = await client.get("/v1/config", headers=headers)
    assert active.json()["version"] == 2

    # Rollback = activating the older version again.
    rollback = await client.post("/v1/config/versions/1/activate", headers=headers)
    assert rollback.status_code == 200
    assert rollback.json()["version"] == 1
    assert rollback.json()["is_active"] is True

    active_after_rollback = await client.get("/v1/config", headers=headers)
    assert active_after_rollback.json()["version"] == 1

    versions = await client.get("/v1/config/versions", headers=headers)
    actives = [v for v in versions.json() if v["is_active"]]
    assert len(actives) == 1
    assert actives[0]["version"] == 1


async def test_activating_unknown_version_is_404(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    resp = await client.post("/v1/config/versions/999/activate", headers=headers)
    assert resp.status_code == 404


async def test_widget_scope_cannot_write_config(client: httpx.AsyncClient, tenant_factory) -> None:
    tenant = await tenant_factory()
    admin_headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    widget_resp = await client.post(
        "/v1/api-keys", json={"name": "widget", "admin": False}, headers=admin_headers
    )
    widget_headers = {"Authorization": f"Bearer {widget_resp.json()['key']}"}

    resp = await client.post("/v1/config", json={"yaml_text": VALID_YAML}, headers=widget_headers)
    assert resp.status_code == 403
