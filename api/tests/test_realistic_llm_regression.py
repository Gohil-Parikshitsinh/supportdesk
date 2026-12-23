"""W4A-001 regression test: the real-LLM bug where a real OpenAI-compatible
provider (Gemini via `LLM_PROVIDER=openai_compatible`) made the agent's
reply literally the text `{"confidence": 1.0}`.

Root cause (see app/agent/graph.py, app/llm/openai_compatible.py):
`plan_node` asked for a `response_schema` that only described `confidence`,
and took the customer-visible answer straight from `response.text` --
which, for a real `response_format: json_schema` call, *is* the entire raw
JSON object, not plain text. The non-realistic `FakeLLM` hands a script's
`.text`/`.parsed` through as two independent fields, so no FakeLLM-backed
test before this one ever actually exercised that "real JSON content"
shape -- `fake_llm.realistic = True` (see app/contracts/testing.py) closes
that gap by deriving `.parsed` from `.text` the same one-way way a real
client does, so this test fails against the pre-fix code (a plain `plan`
node reading `response.text`) and passes against the fix (reading
`response.parsed["answer"]`).
"""

import re

import httpx

from app.contracts.testing import FakeLLM, FakeLLMRule


async def test_chat_reply_is_plain_text_never_raw_json(
    client: httpx.AsyncClient, tenant_factory, fake_llm: FakeLLM
) -> None:
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}

    fake_llm.realistic = True
    fake_llm.rules = [
        FakeLLMRule(
            pattern=re.compile(r"\[\[ROUTE\]\]", re.S), parsed={"intent": "small_talk"}
        ),
        FakeLLMRule(
            pattern=re.compile(r"\[\[PLAN\]\]", re.S),
            parsed={"answer": "Hi there! How can I help you today?", "confidence": 0.95},
        ),
    ]

    resp = await client.post(
        "/v1/chat/messages",
        json={"text": "hello!", "client_msg_id": "realistic-1"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()

    # The literal bug: the customer sees the raw structured-output JSON
    # instead of the answer it carries.
    assert result["text"] != '{"confidence": 1.0}'
    assert not result["text"].strip().startswith("{")
    assert result["text"] == "Hi there! How can I help you today?"
    assert result["confidence"] == 0.95


async def test_realistic_fakellm_text_is_the_raw_json_the_client_actually_returns(
    fake_llm: FakeLLM,
) -> None:
    """Unit-level sanity check on the realistic-mode double itself (not
    the graph): confirms it genuinely mimics a real OpenAI-compatible
    response shape (the whole message content is the schema JSON, with
    `.parsed` derived from it) rather than silently keeping the
    easy-mode behavior."""
    from app.contracts.models import ChatMsg

    fake_llm.realistic = True
    fake_llm.default_rule = FakeLLMRule(
        pattern=re.compile(r".*", re.S),
        parsed={"answer": "hello", "confidence": 0.5},
    )
    response = await fake_llm.complete(
        [ChatMsg(role="user", content="hi")],
        response_schema={"type": "object", "properties": {"answer": {}, "confidence": {}}},
    )
    assert response.text == '{"answer": "hello", "confidence": 0.5}'
    assert response.parsed == {"answer": "hello", "confidence": 0.5}
