import httpx
import respx

from app.contracts.models import ChatMsg, ToolSpec
from app.llm.openai_compatible import OpenAICompatibleLLM

BASE_URL = "https://api.example.com/v1"


def _llm() -> OpenAICompatibleLLM:
    return OpenAICompatibleLLM(api_key="test-key", model="gpt-test", base_url=BASE_URL)


@respx.mock
async def test_plain_text_completion() -> None:
    respx.post(f"{BASE_URL}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-test",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Hello there!"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
            },
        )
    )
    response = await _llm().complete([ChatMsg(role="user", content="hi")])
    assert response.text == "Hello there!"
    assert response.tool_calls == []
    assert response.usage.input_tokens == 12
    assert response.usage.output_tokens == 3
    assert response.model == "gpt-test"


@respx.mock
async def test_tool_call_is_parsed() -> None:
    respx.post(f"{BASE_URL}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "chatcmpl-2",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-test",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_order",
                                        "arguments": '{"order_id": "KC-1001"}',
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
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
async def test_structured_output_is_parsed() -> None:
    respx.post(f"{BASE_URL}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "chatcmpl-3",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-test",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": '{"intent": "question"}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9},
            },
        )
    )
    response = await _llm().complete(
        [ChatMsg(role="user", content="hi")],
        response_schema={"type": "object", "properties": {"intent": {"type": "string"}}},
    )
    assert response.parsed == {"intent": "question"}


@respx.mock
async def test_retries_on_429_then_succeeds() -> None:
    route = respx.post(f"{BASE_URL}/chat/completions")
    route.side_effect = [
        httpx.Response(429, json={"error": {"message": "rate limited"}}),
        httpx.Response(
            200,
            json={
                "id": "chatcmpl-4",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-test",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        ),
    ]
    response = await _llm().complete([ChatMsg(role="user", content="hi")])
    assert response.text == "ok"
    assert route.call_count == 2
