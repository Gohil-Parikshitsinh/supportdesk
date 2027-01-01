import httpx

from app.middleware import body_limit


async def test_oversized_json_body_rejected_with_413(client: httpx.AsyncClient) -> None:
    oversized = b'{"text": "' + (b"a" * (body_limit._DEFAULT_MAX_BYTES + 1)) + b'"}'
    resp = await client.post(
        "/v1/chat/messages",
        content=oversized,
        headers={"Content-Type": "application/json", "Authorization": "Bearer sd_pub_whatever"},
    )
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "payload_too_large"


async def test_content_length_header_short_circuits_without_reading_body(
    client: httpx.AsyncClient,
) -> None:
    """A lying/huge Content-Length is rejected from the header alone --
    this is the fast path that never touches the stream."""
    resp = await client.post(
        "/v1/chat/messages",
        content=b"{}",
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(body_limit._DEFAULT_MAX_BYTES * 10),
            "Authorization": "Bearer sd_pub_whatever",
        },
    )
    assert resp.status_code == 413


async def test_documents_endpoint_has_a_larger_body_budget(client: httpx.AsyncClient) -> None:
    """A body over the default 1 MiB limit but under /v1/documents'
    override is let through this middleware (it may still fail later for
    an unrelated reason -- bad auth/multipart shape -- but never 413)."""
    over_default_under_override = b"x" * (body_limit._DEFAULT_MAX_BYTES + 1024)
    resp = await client.post(
        "/v1/documents",
        content=over_default_under_override,
        headers={
            "Content-Type": "multipart/form-data; boundary=x",
            "Authorization": "Bearer sd_live_whatever",
        },
    )
    assert resp.status_code != 413


async def test_get_requests_are_never_body_limited(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
