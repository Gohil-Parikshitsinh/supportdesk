import httpx

from app.middleware.request_id import REQUEST_ID_HEADER


async def test_response_gets_a_request_id_when_none_sent(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.headers.get(REQUEST_ID_HEADER)


async def test_response_echoes_an_inbound_request_id(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health", headers={REQUEST_ID_HEADER: "my-correlation-id-123"})
    assert resp.headers[REQUEST_ID_HEADER] == "my-correlation-id-123"


async def test_request_id_present_even_on_error_responses(client: httpx.AsyncClient) -> None:
    resp = await client.get("/v1/conversations")  # no Authorization header -> 401
    assert resp.status_code == 401
    assert resp.headers.get(REQUEST_ID_HEADER)
