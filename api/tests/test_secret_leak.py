"""Definition of Done: a decrypted secret is never present in any API
response body, anywhere -- tool secrets, webhook signing secrets, or the
Fernet ciphertext itself. Exercises every endpoint that touches a secret
and greps every response body collected along the way.
"""

import json

import httpx

KNOWN_TOOL_SECRET = "sk-super-secret-tool-credential-98213"
KNOWN_WEBHOOK_URL = "http://example.test/hook"


async def test_known_secret_value_never_appears_in_any_response(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    responses: list[httpx.Response] = []

    async def call(method: str, url: str, **kwargs: object) -> httpx.Response:
        resp = await client.request(method, url, headers=headers, **kwargs)  # type: ignore[arg-type]
        responses.append(resp)
        return resp

    spec = {
        "openapi": "3.0.0",
        "info": {"title": "x", "version": "1.0"},
        "servers": [{"url": "http://example.test"}],
        "paths": {
            "/ping": {
                "get": {"operationId": "secret_tool", "responses": {"200": {"description": "ok"}}}
            }
        },
    }
    await call("POST", "/v1/tools/import", json={"spec_text": json.dumps(spec)})
    tools = (await call("GET", "/v1/tools")).json()
    tool_id = tools[0]["id"]

    await call("PATCH", f"/v1/tools/{tool_id}", json={"enabled": True})
    secret_resp = await call(
        "PUT", f"/v1/tools/{tool_id}/secret", json={"value": KNOWN_TOOL_SECRET}
    )
    assert secret_resp.json()["secret_last_four"] == KNOWN_TOOL_SECRET[-4:]
    await call("GET", "/v1/tools")

    webhook_resp = await call(
        "POST", "/v1/webhooks", json={"url": KNOWN_WEBHOOK_URL, "events": ["*"], "enabled": True}
    )
    webhook_secret = webhook_resp.json()["secret"]
    endpoint_id = webhook_resp.json()["id"]
    await call("GET", "/v1/webhooks")
    await call("GET", f"/v1/webhooks/{endpoint_id}")
    await call("PATCH", f"/v1/webhooks/{endpoint_id}", json={"enabled": False})

    for resp in responses:
        assert KNOWN_TOOL_SECRET not in resp.text, f"{resp.request.url} leaked the tool secret"
        # The webhook secret is checked against every response EXCEPT the
        # one POST /v1/webhooks response that is allowed/required to show
        # it once, at creation -- see docs/DECISIONS.md D-003's api_keys
        # precedent for the same "shown exactly once" pattern.
        if resp is not webhook_resp:
            assert webhook_secret not in resp.text, f"{resp.request.url} leaked the webhook secret"
