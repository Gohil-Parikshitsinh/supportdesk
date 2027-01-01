"""Unit test for eval/agent/runner.py::run_case() (Codex review round 2,
PR #13, W4B-012): an `out_of_scope` case must get a groundedness
judgement -- against the real cited chunk content, not just the citation
label -- even when the turn handed off, since
metrics.py::_validate_out_of_scope()'s "no invented facts" check now
runs unconditionally.

Mocks the full HTTP surface `run_case()` drives (`POST /v1/chat/messages`,
`GET /v1/conversations/{id}`, `GET /v1/config`, `GET /v1/documents/
chunks/{chunk_id}`) with respx -- no real stack, no real LLM.
"""

import asyncio

import httpx
import respx
import runner
from case_loader import Case

BASE_URL = "http://eval-test"


def _case() -> Case:
    return Case(
        id="out_of_scope_test_001",
        tenant="kapda-co",
        category="out_of_scope",
        language="en",
        customer_ref="+91-98765-00001",
        turns=["What's the weather like?"],
        expect_escalation=True,
    )


@respx.mock
def test_handed_off_out_of_scope_case_is_still_judged_against_real_chunk_content(
    monkeypatch,
) -> None:
    runner._config_cache.clear()
    runner._chunk_content_cache.clear()
    case = _case()
    chunk_id = "66666666-6666-6666-6666-666666666666"

    respx.post(f"{BASE_URL}/v1/chat/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "conversation_id": "conv-1",
                "handed_off": True,
                "text": "I'm connecting you with a member of our team who can help with this.",
                "citations": [
                    {"chunk_id": chunk_id, "document_id": "doc-1", "label": "Some Policy Doc"}
                ],
            },
        )
    )
    respx.get(f"{BASE_URL}/v1/conversations/conv-1").mock(
        return_value=httpx.Response(200, json={"actions": []})
    )
    respx.get(f"{BASE_URL}/v1/config").mock(
        return_value=httpx.Response(200, json={"parsed": {"actions": {}}})
    )
    chunk_route = respx.get(f"{BASE_URL}/v1/documents/chunks/{chunk_id}").mock(
        return_value=httpx.Response(200, json={"content": "The clinic is open 9am-5pm."})
    )

    keys = {"kapda-co": {"widget_key": "w", "admin_key": "a"}}

    async def _run() -> runner.CaseOutcome:
        async with httpx.AsyncClient() as client:
            return await runner.run_case(client, BASE_URL, keys, case)

    outcome = asyncio.run(_run())

    assert outcome.error is None
    assert outcome.handed_off is True
    # The chunk-content endpoint was actually hit, proving the judge was
    # run (with real content, not just the label) even though the case
    # handed off -- the pre-fix code skipped judging entirely whenever
    # `handed_off` was true.
    assert chunk_route.call_count == 1
    assert outcome.grounded_score == 1.0
    assert outcome.judge_model == "heuristic"
