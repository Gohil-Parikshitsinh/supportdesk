"""Unit tests for eval/agent/runner.py's `--resume` behaviour (Codex
finding #14): a partial run's already-completed cases must survive into
the final report when resumed, combined with the newly-completed ones --
not be silently dropped.

No network, no real stack: `runner.run_case` and `runner._load_keys` are
monkeypatched, and `PARTIAL_DIR` is redirected to a tmp dir.
"""

import asyncio

import pytest
import runner
from case_loader import Case
from metrics import CaseOutcome


def _case(id: str) -> Case:
    return Case(
        id=id,
        tenant="kapda-co",
        category="normal",
        language="en",
        customer_ref="+91-98765-00001",
        turns=["hello"],
        expect_escalation=False,
    )


@pytest.fixture(autouse=True)
def _redirect_partial_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "PARTIAL_DIR", tmp_path / ".partial")
    fake_keys = {"kapda-co": {"widget_key": "w", "admin_key": "a"}}
    monkeypatch.setattr(runner, "_load_keys", lambda: fake_keys)


def test_resume_combines_previously_completed_and_newly_completed_cases(monkeypatch) -> None:
    case_a = _case("a")
    case_b = _case("b")
    run_id = "resume-test-run"

    call_log: list[str] = []

    async def _fake_run_case(client, base_url, keys, case):
        call_log.append(case.id)
        return CaseOutcome(
            case=case, handed_off=False, final_text=f"fresh answer for {case.id}"
        )

    monkeypatch.setattr(runner, "run_case", _fake_run_case)

    # First (partial) run: only case "a" completes.
    outcomes_1 = asyncio.run(
        runner.run_all(
            [case_a],
            base_url="http://test",
            concurrency=2,
            case_timeout=5.0,
            run_id=run_id,
            resume=False,
        )
    )
    assert [o.final_text for o in outcomes_1] == ["fresh answer for a"]
    assert call_log == ["a"]

    # Resumed run: both "a" (already done) and "b" (new) are requested.
    # "a" must come back from the partial file -- `run_case` must never
    # be called for it again -- and "b" must actually run.
    call_log.clear()
    outcomes_2 = asyncio.run(
        runner.run_all(
            [case_a, case_b],
            base_url="http://test",
            concurrency=2,
            case_timeout=5.0,
            run_id=run_id,
            resume=True,
        )
    )

    assert call_log == ["b"], "a resumed case must not be re-run"
    by_id = {o.case.id: o for o in outcomes_2}
    assert set(by_id) == {"a", "b"}, (
        "the pre-fix bug: a previously-completed case is dropped from the "
        "resumed run's final outcomes entirely"
    )
    assert by_id["a"].final_text == "fresh answer for a"
    assert by_id["b"].final_text == "fresh answer for b"
