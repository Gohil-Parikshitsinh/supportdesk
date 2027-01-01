import httpx
import respx

from app.contracts.models import ChatMsg, ToolSpec
from app.llm.anthropic_client import AnthropicLLM

BASE_URL = "https://api.anthropic.example.com"


def _llm() -> AnthropicLLM:
    return AnthropicLLM(api_key="test-key", model="claude-test", base_url=BASE_URL)


@respx.mock
async def test_plain_text_completion() -> None:
    respx.post(f"{BASE_URL}/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": [{"type": "text", "text": "Hello there!"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 10, "output_tokens": 4},
            },
        )
    )
    response = await _llm().complete(
        [ChatMsg(role="system", content="Be nice."), ChatMsg(role="user", content="hi")]
    )
    assert response.text == "Hello there!"
    assert response.usage.input_tokens == 10
    assert response.usage.output_tokens == 4


@respx.mock
async def test_tool_call_is_parsed() -> None:
    respx.post(f"{BASE_URL}/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "msg_2",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "get_order",
                        "input": {"order_id": "KC-1001"},
                    }
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 10, "output_tokens": 4},
            },
        )
    )
    tools = [
        ToolSpec(name="get_order", description="Get an order", input_schema={"type": "object"})
    ]
    response = await _llm().complete(
        [ChatMsg(role="user", content="where is my order")], tools=tools
    )
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].name == "get_order"
    assert response.tool_calls[0].args == {"order_id": "KC-1001"}


@respx.mock
async def test_structured_output_forces_schema_tool() -> None:
    route = respx.post(f"{BASE_URL}/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "msg_3",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_2",
                        "name": "respond_with_schema",
                        "input": {"intent": "question"},
                    }
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 10, "output_tokens": 4},
            },
        )
    )
    response = await _llm().complete(
        [ChatMsg(role="user", content="hi")],
        response_schema={"type": "object", "properties": {"intent": {"type": "string"}}},
    )
    assert response.parsed == {"intent": "question"}
    sent_body = route.calls.last.request.content
    assert b"respond_with_schema" in sent_body


@respx.mock
async def test_structured_output_and_real_tools_lets_model_choose_a_tool() -> None:
    """W4A-002: `response_schema` + `tools` together must not force the
    schema tool and make the real ones unreachable (the pre-fix
    behavior) -- the model must be free to call a real tool instead, same
    as `OpenAICompatibleLLM`'s `response_format` + `tools`."""
    route = respx.post(f"{BASE_URL}/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "msg_5",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_3",
                        "name": "get_order",
                        "input": {"order_id": "KC-1001"},
                    }
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 10, "output_tokens": 4},
            },
        )
    )
    tools = [
        ToolSpec(name="get_order", description="Get an order", input_schema={"type": "object"})
    ]
    response = await _llm().complete(
        [ChatMsg(role="user", content="where is my order")],
        tools=tools,
        response_schema={
            "type": "object",
            "properties": {"answer": {"type": "string"}, "confidence": {"type": "number"}},
            "required": ["answer", "confidence"],
        },
    )
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].name == "get_order"
    assert response.parsed is None

    sent_body = route.calls.last.request.content
    assert b"respond_with_schema" in sent_body  # offered alongside the real tool
    assert b'"get_order"' in sent_body
    assert b'"type": "auto"' in sent_body or b'"type":"auto"' in sent_body


@respx.mock
async def test_business_tool_named_respond_with_schema_is_not_misidentified() -> None:
    """A real, tenant-imported tool could legitimately be named
    `respond_with_schema` -- the exact name this client's own synthetic
    schema tool would otherwise use. If both were sent under the same
    name, the response parser couldn't tell a genuine call to that
    business tool apart from the schema response and would silently drop
    it (never executing it) -- see `_unique_schema_tool_name`."""
    route = respx.post(f"{BASE_URL}/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "msg_6",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_4",
                        "name": "respond_with_schema",  # the business tool's real name
                        "input": {"order_id": "KC-1001"},
                    }
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 10, "output_tokens": 4},
            },
        )
    )
    tools = [
        ToolSpec(
            name="respond_with_schema",
            description="A real business tool that happens to share this name",
            input_schema={"type": "object"},
        )
    ]
    response = await _llm().complete(
        [ChatMsg(role="user", content="do the business thing")],
        tools=tools,
        response_schema={"type": "object", "properties": {"answer": {"type": "string"}}},
    )
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].name == "respond_with_schema"
    assert response.tool_calls[0].args == {"order_id": "KC-1001"}
    assert response.parsed is None

    sent_body = route.calls.last.request.content
    # The synthetic schema tool was renamed to avoid the collision.
    assert b"respond_with_schema__1" in sent_body


@respx.mock
async def test_retries_on_overloaded_then_succeeds() -> None:
    route = respx.post(f"{BASE_URL}/v1/messages")
    route.side_effect = [
        httpx.Response(529, json={"error": {"type": "overloaded_error", "message": "overloaded"}}),
        httpx.Response(
            200,
            json={
                "id": "msg_4",
                "type": "message",
                "role": "assistant",
                "model": "claude-test",
                "content": [{"type": "text", "text": "ok"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        ),
    ]
    response = await _llm().complete([ChatMsg(role="user", content="hi")])
    assert response.text == "ok"
    assert route.call_count == 2
