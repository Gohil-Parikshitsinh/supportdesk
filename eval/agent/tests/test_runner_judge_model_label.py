"""Unit tests for eval/agent/runner.py's run-level judge-model label
(Codex finding #13): it must never claim a real judge model's name for a
run where some or all cases actually fell back to the heuristic scorer."""

from case_loader import Case
from metrics import CaseOutcome
from runner import _run_judge_model_label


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


def test_label_is_the_real_model_when_every_judged_case_used_it() -> None:
    outcomes = [
        CaseOutcome(case=_case("c1"), handed_off=False, final_text="ok", judge_model="gpt-4o-mini"),
        CaseOutcome(case=_case("c2"), handed_off=False, final_text="ok", judge_model="gpt-4o-mini"),
    ]
    assert _run_judge_model_label(outcomes) == "gpt-4o-mini"


def test_label_is_heuristic_when_every_judged_case_fell_back() -> None:
    outcomes = [
        CaseOutcome(case=_case("c1"), handed_off=False, final_text="ok", judge_model="heuristic"),
        CaseOutcome(case=_case("c2"), handed_off=False, final_text="ok", judge_model="heuristic"),
    ]
    assert _run_judge_model_label(outcomes) == "heuristic (no real LLM reachable)"


def test_label_discloses_a_partial_fallback_rather_than_the_bare_model_name() -> None:
    """The exact bug: a real judge configured and used for *some* cases
    (so a naive label would show the real model name) while *other*
    cases silently fell back -- the label must say so, not just print
    "gpt-4o-mini" as if every score came from it."""
    outcomes = [
        CaseOutcome(case=_case("c1"), handed_off=False, final_text="ok", judge_model="gpt-4o-mini"),
        CaseOutcome(case=_case("c2"), handed_off=False, final_text="ok", judge_model="heuristic"),
        CaseOutcome(case=_case("c3"), handed_off=False, final_text="ok", judge_model="heuristic"),
    ]
    label = _run_judge_model_label(outcomes)
    assert label == "gpt-4o-mini (heuristic fallback on 2/3 judged cases)"


def test_label_falls_back_to_the_configured_guess_when_nothing_was_ever_judged() -> None:
    outcomes = [CaseOutcome(case=_case("c1"), handed_off=True, final_text="")]
    # No real judge configured in this sandbox (LLM_PROVIDER=fake) --
    # judge_model_label()'s own default.
    assert _run_judge_model_label(outcomes) == "heuristic (no real LLM reachable)"
