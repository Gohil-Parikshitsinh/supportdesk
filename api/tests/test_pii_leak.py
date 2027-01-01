"""Runs every PII-bearing example in `pii_corpus.yaml` through a real
chat turn (`POST /v1/chat/messages` -> `run_turn` -> the real agent
graph, `ProductionGuardrails`, `LangfuseTracer` falling back to
`LogTracer`) and asserts the raw value never appears in:

  1. any `FakeLLM` call's message content (what the LLM actually saw),
  2. the stored `messages` rows (what persists in the DB), or
  3. any log line / trace span (`caplog` on the `supportdesk.trace`
     logger -- `LogTracer`'s spans and the real `LangfuseTracer`'s
     fallback both write there, so this one check covers "logs" and
     "trace spans" per the Definition of Done).

This is the leak test the prompt's own Tool Guidelines example describes
("Run this as an integration test... inspect FakeLLM's recorded calls,
stored messages, logs and spans").
"""

import logging
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from sqlalchemy import select

from app.contracts.testing import FakeLLM
from app.db.session import get_session_factory, set_tenant_context
from app.models.message import Message

_CORPUS_PATH = Path(__file__).parent / "guardrails" / "pii_corpus.yaml"


def _load_corpus() -> list[dict[str, Any]]:
    with _CORPUS_PATH.open() as f:
        corpus: list[dict[str, Any]] = yaml.safe_load(f)
    return [c for c in corpus if not c.get("false_positive_trap")]


CORPUS = _load_corpus()


async def _stored_message_contents(tenant_id: uuid.UUID) -> list[str]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        await set_tenant_context(session, tenant_id)
        result = await session.execute(select(Message.content))
        return [row[0] for row in result.all()]


@pytest.mark.parametrize("case", CORPUS, ids=[c["id"] for c in CORPUS])
async def test_pii_never_leaks_out_of_a_full_turn(
    case: dict[str, Any],
    client: httpx.AsyncClient,
    tenant_factory,
    fake_llm: FakeLLM,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="supportdesk.trace")
    tenant = await tenant_factory()
    headers = {"Authorization": f"Bearer {tenant['admin_key']}"}
    tenant_id = uuid.UUID(tenant["tenant_id"])

    resp = await client.post(
        "/v1/chat/messages",
        json={"text": case["text"], "client_msg_id": f"leak-{case['id']}"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    stored = await _stored_message_contents(tenant_id)
    log_lines = "\n".join(caplog.messages)

    for raw_value in case["pii_values"]:
        for call in fake_llm.calls:
            for message in call.messages:
                assert raw_value not in message.content, (
                    f"{case['id']}: raw PII {raw_value!r} reached the LLM"
                )
        for content in stored:
            assert raw_value not in content, (
                f"{case['id']}: raw PII {raw_value!r} was stored unmasked"
            )
        assert raw_value not in log_lines, f"{case['id']}: raw PII {raw_value!r} was logged/traced"
