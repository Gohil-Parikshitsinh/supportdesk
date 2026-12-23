import re

from app.contracts.models import ChatMsg, ToolCall
from app.contracts.testing import FakeLLM, FakeLLMRule


async def test_default_rule_used_when_nothing_matches() -> None:
    llm = FakeLLM()
    response = await llm.complete([ChatMsg(role="user", content="asdkjhasdkjh")])
    assert response.text
    assert len(llm.calls) == 1
    assert llm.calls[0].messages[0].content == "asdkjhasdkjh"


async def test_first_matching_rule_wins() -> None:
    llm = FakeLLM(
        rules=[
            FakeLLMRule(pattern=re.compile("refund"), text="first"),
            FakeLLMRule(pattern=re.compile("refund"), text="second"),
        ]
    )
    response = await llm.complete([ChatMsg(role="user", content="I want a refund")])
    assert response.text == "first"


async def test_rule_can_return_tool_calls_and_parsed() -> None:
    llm = FakeLLM(
        rules=[
            FakeLLMRule(
                pattern=re.compile("refund"),
                text="Sure, refunding now [1]",
                tool_calls=[ToolCall(id="1", name="create_refund", args={"order_id": "KC-1001"})],
                parsed={"confidence": 0.9},
            )
        ]
    )
    response = await llm.complete([ChatMsg(role="user", content="refund my order")])
    assert response.tool_calls[0].name == "create_refund"
    assert response.parsed == {"confidence": 0.9}


async def test_matches_against_system_message_marker_too() -> None:
    """Scenario tests key rules off a literal marker a graph node's own
    system prompt carries (e.g. `[[ROUTE]]`) combined with the user's
    text, since route and plan both call the same FakeLLM."""
    pattern = re.compile(r"\[\[ROUTE\]\].*refund", re.S)
    llm = FakeLLM(rules=[FakeLLMRule(pattern=pattern, parsed={"intent": "action"})])
    response = await llm.complete(
        [
            ChatMsg(role="system", content="[[ROUTE]] classify the intent"),
            ChatMsg(role="user", content="I want a refund"),
        ]
    )
    assert response.parsed == {"intent": "action"}


async def test_records_tools_and_response_schema_passed_in() -> None:
    from app.contracts.models import ToolSpec

    llm = FakeLLM()
    tools = [ToolSpec(name="get_order", description="...", input_schema={})]
    schema = {"type": "object"}
    await llm.complete(
        [ChatMsg(role="user", content="hi")], tools=tools, response_schema=schema, temperature=0.2
    )
    assert llm.calls[0].tools == tools
    assert llm.calls[0].response_schema == schema
    assert llm.calls[0].temperature == 0.2


async def test_usage_is_populated() -> None:
    llm = FakeLLM()
    response = await llm.complete([ChatMsg(role="user", content="hello there")])
    assert response.usage.input_tokens > 0
