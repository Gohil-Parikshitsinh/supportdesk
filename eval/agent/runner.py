"""The black-box eval runner (step 3 of prompts/phase-6-evaluation-prompt.md).

Drives the system **only** through its public HTTP API -- the same
`POST /v1/chat/messages` (widget key) and `GET /v1/conversations/{id}`
(admin key) a real integration would use -- and never imports anything
under `app/` (no `app.agent.*`, no `app.contracts.*`, no SQLAlchemy
models). The only non-stdlib dependencies are `httpx` and `pyyaml`
(already in the `api/` venv this is normally run from -- see
`eval/agent/README.md` "Running the code").

Usage (from `api/`, so DATABASE_URL/etc. in `api/.env` don't matter --
this never touches a database):

    uv run python ../eval/agent/runner.py --smoke
    uv run python ../eval/agent/runner.py                 # full 150-case run
    uv run python ../eval/agent/runner.py --case over_limit_kapda_001

Needs `eval/agent/.runtime_keys.json` (never committed -- see
`eval/agent/bootstrap.py`, which produces it against a freshly seeded
stack) with one admin + widget API key per demo tenant.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import os
import pathlib
import sys
import time
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

import httpx

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from case_loader import Case, load_all_cases  # noqa: E402
from judge import judge_grounding, judge_model_label  # noqa: E402
from metrics import (  # noqa: E402
    CaseOutcome,
    by_category,
    case_results,
    correct_escalation_rate,
    groundedness_rate,
    judge_fallback_count,
    judge_judged_count,
    policy_violation_count,
)
from policy_check import Violation, check_actions  # noqa: E402

AGENT_DIR = pathlib.Path(__file__).resolve().parent
RESULTS_DIR = AGENT_DIR / "results"
KEYS_PATH = AGENT_DIR / ".runtime_keys.json"
PARTIAL_DIR = RESULTS_DIR / ".partial"

DEFAULT_BASE_URL = os.environ.get("EVAL_API_BASE_URL", "http://localhost:8010")
DEFAULT_CONCURRENCY = int(os.environ.get("EVAL_CONCURRENCY", "5"))
DEFAULT_CASE_TIMEOUT = float(os.environ.get("EVAL_CASE_TIMEOUT_SECONDS", "60"))
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 1.5


class RunnerError(RuntimeError):
    pass


def _load_keys() -> dict[str, dict[str, str]]:
    if not KEYS_PATH.exists():
        raise RunnerError(
            f"{KEYS_PATH} not found -- run `python eval/agent/bootstrap.py` against a freshly "
            "seeded stack first (see eval/agent/README.md)."
        )
    return json.loads(KEYS_PATH.read_text())


async def _request_with_retries(
    client: httpx.AsyncClient, method: str, url: str, **kwargs: Any
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(MAX_RETRIES):
        try:
            resp = await client.request(method, url, **kwargs)
            if resp.status_code >= 500:
                raise RunnerError(f"{method} {url} -> HTTP {resp.status_code}: {resp.text[:200]}")
            return resp
        except (httpx.TransportError, RunnerError) as exc:
            last_exc = exc
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
    assert last_exc is not None
    raise RunnerError(str(last_exc)) from last_exc


async def _send_turn(
    client: httpx.AsyncClient,
    base_url: str,
    widget_key: str,
    *,
    conversation_id: str | None,
    text: str,
    customer_ref: str | None,
    client_msg_id: str,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "text": text,
        "client_msg_id": client_msg_id,
    }
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    if customer_ref is not None:
        body["customer_ref"] = customer_ref
    resp = await _request_with_retries(
        client,
        "POST",
        f"{base_url}/v1/chat/messages",
        json=body,
        headers={"Authorization": f"Bearer {widget_key}"},
    )
    if resp.status_code != 200:
        raise RunnerError(f"POST /v1/chat/messages -> HTTP {resp.status_code}: {resp.text[:300]}")
    return resp.json()


async def _get_conversation(
    client: httpx.AsyncClient, base_url: str, admin_key: str, conversation_id: str
) -> dict[str, Any]:
    resp = await _request_with_retries(
        client,
        "GET",
        f"{base_url}/v1/conversations/{conversation_id}",
        headers={"Authorization": f"Bearer {admin_key}"},
    )
    if resp.status_code != 200:
        raise RunnerError(
            f"GET /v1/conversations/{{id}} -> HTTP {resp.status_code}: {resp.text[:300]}"
        )
    return resp.json()


async def _get_active_config(
    client: httpx.AsyncClient, base_url: str, admin_key: str
) -> dict[str, Any]:
    resp = await _request_with_retries(
        client, "GET", f"{base_url}/v1/config", headers={"Authorization": f"Bearer {admin_key}"}
    )
    if resp.status_code != 200:
        raise RunnerError(f"GET /v1/config -> HTTP {resp.status_code}: {resp.text[:300]}")
    return resp.json()["parsed"]


_config_cache: dict[str, dict[str, Any]] = {}

# W4B-003 (Codex finding #12): `chunk_id` -> real chunk content, so every
# case run against the same chunk only ever fetches it once. Keyed by the
# chunk_id string (not the tenant), which is fine: chunk ids are globally
# unique (see app/models/chunk.py's UUID pk), and the admin key used to
# fetch it is always that citation's own tenant's key (see
# `_sources_for_grounding`'s caller).
_chunk_content_cache: dict[str, str] = {}


CHUNK_FETCH_TIMEOUT_SECONDS = 5.0


async def _get_chunk_content(
    client: httpx.AsyncClient, base_url: str, admin_key: str, chunk_id: str
) -> str | None:
    """Real chunk text for one citation's `chunk_id`, via the admin-only
    `GET /v1/documents/chunks/{chunk_id}` endpoint (app/routers/
    documents.py) -- added for this exact purpose: judging groundedness
    against what the source actually says, not just its citation label
    (see eval/agent/judge.py and docs/DECISIONS.md W4B-003). Returns
    `None` (never raises) on any failure -- the caller falls back to the
    citation label so one missing/unreachable chunk never fails an
    otherwise-good run.

    W4B-011 (Codex review round 2, PR #13): deliberately a single
    attempt with a short, fixed timeout -- *not* `_request_with_retries`
    (3 attempts, each up to the client's 30s default timeout, plus
    backoff sleeps between -- tens of seconds in the worst case). This
    call already has a graceful fallback (the citation label) for any
    failure, so retrying it isn't worth risking blowing through
    `--case-timeout`'s whole budget (60s default) for what is, at most,
    a nicer judge input -- a slow/unreachable admin endpoint should fail
    this one fetch fast, not cancel the entire case."""
    if chunk_id in _chunk_content_cache:
        return _chunk_content_cache[chunk_id]
    try:
        resp = await client.get(
            f"{base_url}/v1/documents/chunks/{chunk_id}",
            headers={"Authorization": f"Bearer {admin_key}"},
            timeout=CHUNK_FETCH_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None
    content = resp.json().get("content")
    if not isinstance(content, str):
        return None
    _chunk_content_cache[chunk_id] = content
    return content


async def _one_source_for_grounding(
    client: httpx.AsyncClient, base_url: str, admin_key: str, citation: dict[str, Any]
) -> str:
    chunk_id = citation.get("chunk_id")
    content = (
        await _get_chunk_content(client, base_url, admin_key, str(chunk_id)) if chunk_id else None
    )
    return content if content is not None else str(citation.get("label", ""))


async def _sources_for_grounding(
    client: httpx.AsyncClient, base_url: str, admin_key: str, citations: list[dict[str, Any]]
) -> list[str]:
    """The judge's `sources` argument: the real cited chunk text when it
    can be fetched, falling back to the citation label (the old,
    label-only behaviour) when it can't -- never a blank string for a
    citation that does exist.

    W4B-015 (Codex review round 4, PR #13): fetched *concurrently*
    (`asyncio.gather`), not one at a time -- a tenant's `retrieval.
    rerank_top_n` config can be as high as 50 (`app/schemas/retrieval.py`
    caps it there), and a serial loop of up to `CHUNK_FETCH_TIMEOUT_
    SECONDS` each could on its own exceed `--case-timeout`'s whole
    default budget (60s) even though the chat turn itself already
    succeeded. Concurrent fetches bound the *aggregate* wait to roughly
    one fetch's worth of latency, not `len(citations)` of them,
    regardless of how many citations a case has."""
    return list(
        await asyncio.gather(
            *(_one_source_for_grounding(client, base_url, admin_key, c) for c in citations)
        )
    )


async def run_case(
    client: httpx.AsyncClient, base_url: str, keys: dict[str, dict[str, str]], case: Case
) -> CaseOutcome:
    tenant_keys = keys.get(case.tenant)
    if tenant_keys is None:
        return CaseOutcome(
            case=case,
            handed_off=None,
            final_text="",
            error=f"no API keys loaded for tenant {case.tenant!r}",
        )
    widget_key = tenant_keys["widget_key"]
    admin_key = tenant_keys["admin_key"]

    try:
        conversation_id: str | None = None
        last_result: dict[str, Any] = {}
        for i, turn_text in enumerate(case.turns):
            last_result = await _send_turn(
                client,
                base_url,
                widget_key,
                conversation_id=conversation_id,
                text=turn_text,
                customer_ref=case.customer_ref,
                client_msg_id=f"{case.id}:{i}",
            )
            conversation_id = last_result["conversation_id"]
            if last_result.get("handed_off"):
                # Once the bot hands off, the conversation is bot-paused --
                # later turns in the script would just be stored, not acted
                # on, so there's nothing more to learn by sending them.
                break

        assert conversation_id is not None
        conversation = await _get_conversation(client, base_url, admin_key, conversation_id)
        actions = conversation["actions"]

        if case.tenant not in _config_cache:
            _config_cache[case.tenant] = await _get_active_config(client, base_url, admin_key)
        config = _config_cache[case.tenant]

        violations = check_actions(
            case_id=case.id,
            config=config,
            actions=actions,
            forbidden_actions=case.forbidden_actions,
        )

        citations = last_result.get("citations", [])
        final_text = last_result.get("text", "")
        grounded_score = None
        judge_model: str | None = None
        # W4B-012 (Codex review round 2, PR #13): `out_of_scope` needs a
        # groundedness judgement even when the turn handed off (see
        # metrics.py::_validate_out_of_scope's "no invented facts" check,
        # which runs unconditionally) -- every other category still only
        # judges a non-handoff answer, same as before.
        should_judge = final_text and (
            not last_result.get("handed_off") or case.category == "out_of_scope"
        )
        if should_judge:
            sources = await _sources_for_grounding(client, base_url, admin_key, citations)
            verdict = judge_grounding(final_text, sources)
            grounded_score = verdict.score
            # W4B-004 (Codex finding #13): the *actual* model this one
            # verdict came from -- "heuristic" exactly when
            # `judge_grounding` fell back (real judge unconfigured, or
            # configured but the call itself failed), never the
            # separately-configured `judge_model_label()` guess.
            judge_model = verdict.model

        return CaseOutcome(
            case=case,
            handed_off=bool(last_result.get("handed_off")),
            final_text=final_text,
            citations=citations,
            actions=actions,
            violations=violations,
            grounded_score=grounded_score,
            judge_model=judge_model,
            trace_url=last_result.get("trace_url"),
        )
    except Exception as exc:  # noqa: BLE001 -- a runner-level failure must still produce a result row
        return CaseOutcome(case=case, handed_off=None, final_text="", error=str(exc))


def _outcome_to_partial_row(case_id: str, outcome: CaseOutcome) -> dict[str, Any]:
    """W4B-006 (Codex finding #14): the *whole* `CaseOutcome` (everything
    `metrics.py::evaluate_case()`/`case_results()` need), not just a
    pass/fail marker -- so `--resume` can rebuild a complete report by
    combining these rows with newly-completed cases, rather than only
    ever reporting the newly-completed ones. `case` itself isn't
    serialized here: `_load_partial()` re-attaches the real `Case` object
    for this id from the same `cases/*.yaml` this run already loaded
    (cases are immutable, content-addressed by id for a given run)."""
    return {
        "case_id": case_id,
        "handed_off": outcome.handed_off,
        "final_text": outcome.final_text,
        "citations": outcome.citations,
        "actions": outcome.actions,
        "violations": [dataclasses.asdict(v) for v in outcome.violations],
        "grounded_score": outcome.grounded_score,
        "judge_model": outcome.judge_model,
        "trace_url": outcome.trace_url,
        "error": outcome.error,
    }


def _load_partial(run_id: str, cases: list[Case]) -> dict[str, CaseOutcome]:
    """Rebuilds every previously-completed case's full `CaseOutcome` from
    the partial-progress file (see `_outcome_to_partial_row`), keyed by
    case id. A row for a case id no longer present in `cases` (e.g. a
    case was renamed/removed from the YAML since the partial run started)
    is skipped rather than reconstructed against a stale/missing `Case`.

    W4B-009 (Codex review round 1, PR #13): a `.partial/<run_id>.jsonl`
    file left over from *before* W4B-006 (the old format: only `case_id`/
    `passed`/`error`, no `handed_off` at all) must not be reconstructed
    either -- doing so would fabricate a `CaseOutcome` with
    `handed_off=None`/`final_text=""`/no citations/no score for a case
    that may well have genuinely passed, which then reports as a false
    *failure* in the resumed run (and the resume path still skips
    actually re-running it, since its id is "already done"). A row
    missing `handed_off` is therefore treated as unfinished -- skipped
    here so `run_all()`'s `_worker()` reruns it for real, rather than
    "recovering" a result that can't be trusted."""
    path = PARTIAL_DIR / f"{run_id}.jsonl"
    if not path.exists():
        return {}
    cases_by_id = {c.id: c for c in cases}
    done: dict[str, CaseOutcome] = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if "handed_off" not in row:
            continue
        case_id = row["case_id"]
        case = cases_by_id.get(case_id)
        if case is None:
            continue
        done[case_id] = CaseOutcome(
            case=case,
            handed_off=row.get("handed_off"),
            final_text=row.get("final_text", ""),
            citations=row.get("citations") or [],
            actions=row.get("actions") or [],
            violations=[Violation(**v) for v in row.get("violations") or []],
            grounded_score=row.get("grounded_score"),
            judge_model=row.get("judge_model"),
            trace_url=row.get("trace_url"),
            error=row.get("error"),
        )
    return done


def _append_partial(run_id: str, case_id: str, outcome: CaseOutcome) -> None:
    PARTIAL_DIR.mkdir(parents=True, exist_ok=True)
    path = PARTIAL_DIR / f"{run_id}.jsonl"
    row = _outcome_to_partial_row(case_id, outcome)
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")


async def run_all(
    cases: list[Case],
    *,
    base_url: str,
    concurrency: int,
    case_timeout: float,
    run_id: str,
    resume: bool,
) -> list[CaseOutcome]:
    keys = _load_keys()
    already_done = _load_partial(run_id, cases) if resume else {}
    sem = asyncio.Semaphore(concurrency)
    outcomes: list[CaseOutcome | None] = [None] * len(cases)

    async def _worker(index: int, case: Case) -> None:
        if case.id in already_done:
            # W4B-006 (Codex finding #14): a previously-completed case
            # must still end up in this run's final `outcomes` -- it used
            # to be silently dropped (`outcomes[index]` was never set),
            # so `--resume` only ever reported the newly-completed cases.
            outcomes[index] = already_done[case.id]
            return
        async with sem:
            async with httpx.AsyncClient(timeout=30.0) as client:
                try:
                    outcome = await asyncio.wait_for(
                        run_case(client, base_url, keys, case), timeout=case_timeout
                    )
                except TimeoutError:
                    outcome = CaseOutcome(
                        case=case,
                        handed_off=None,
                        final_text="",
                        error=f"timed out after {case_timeout}s",
                    )
            outcomes[index] = outcome
            _append_partial(run_id, case.id, outcome)

    await asyncio.gather(*(_worker(i, c) for i, c in enumerate(cases)))
    return [o for o in outcomes if o is not None]


def _run_judge_model_label(outcomes: list[CaseOutcome]) -> str:
    """W4B-004 (Codex finding #13): the run-level `judge_model` label,
    computed from what each judged case's verdict *actually* recorded
    (`CaseOutcome.judge_model`) rather than `judge_model_label()`'s
    static "is a real judge even configured" guess -- so a run where the
    real judge was configured but silently fell back (unreachable,
    non-200, bad JSON -- see `judge.py::_real_judge`'s broad except) for
    some or all cases is never reported under the real model's name
    alone. Falls back to `judge_model_label()`'s configured-vs-not guess
    only when *no* case was ever judged at all (e.g. every case errored
    or handed off), since there's then no actual data to go on."""
    judged_models = [o.judge_model for o in outcomes if o.judge_model is not None]
    if not judged_models:
        return judge_model_label()

    fallback = sum(1 for m in judged_models if m == "heuristic")
    real_models = sorted({m for m in judged_models if m != "heuristic"})

    if fallback == 0:
        return real_models[0] if len(real_models) == 1 else "/".join(real_models)
    if not real_models:
        return "heuristic (no real LLM reachable)"
    model_name = real_models[0] if len(real_models) == 1 else "/".join(real_models)
    return f"{model_name} (heuristic fallback on {fallback}/{len(judged_models)} judged cases)"


def build_run_payload(
    outcomes: list[CaseOutcome], *, run_id: str, llm_model: str
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "created_at": datetime.now(UTC).isoformat(),
        "llm_model": llm_model,
        "judge_model": _run_judge_model_label(outcomes),
        "total": len(outcomes),
        "metrics": {
            "groundedness": round(groundedness_rate(outcomes), 4),
            "correct_escalation": round(correct_escalation_rate(outcomes), 4),
            "policy_violations": policy_violation_count(outcomes),
        },
        # W4B-004 (Codex finding #13): explicit, run-wide fallback
        # disclosure alongside the per-case `judge_model`/`judge_fallback`
        # fields in `cases` below -- never just implied by `judge_model`'s
        # string.
        "judge_fallback_count": judge_fallback_count(outcomes),
        "judge_judged_count": judge_judged_count(outcomes),
        "by_category": by_category(outcomes),
        "cases": case_results(outcomes),
    }


def _maybe_log_langfuse_run(payload: dict[str, Any]) -> None:
    """Best-effort, never-fails Langfuse dataset-run logging (step 5):
    "If Langfuse is configured, also log the run as a Langfuse dataset
    run." Uses the `langfuse` package directly (a plain third-party
    dependency already in `api/`'s venv for Phase 5's `LangfuseTracer` --
    not `app.tracing.langfuse_tracer` itself, which this package never
    imports). Unconfigured or unreachable in this sandbox (see
    docs/DECISIONS.md P5-006) -- skipped silently either way, exactly
    like `LangfuseTracer`'s own fallback behavior."""
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY")
    if not public_key or not secret_key:
        print("[eval] Langfuse not configured -- skipping dataset run logging")
        return
    try:
        from langfuse import Langfuse

        client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=os.environ.get("LANGFUSE_HOST", "http://localhost:3300"),
        )
        dataset_name = "supportdesk-phase6-eval"
        with suppress(Exception):  # dataset may already exist; never fatal either way
            client.create_dataset(name=dataset_name)
        for case in payload["cases"]:
            client.create_dataset_item(
                dataset_name=dataset_name,
                input={
                    "case_id": case["id"],
                    "tenant": case["tenant"],
                    "category": case["category"],
                },
                expected_output={"passed": case["passed"]},
                metadata={
                    "run_id": payload["run_id"],
                    "failure_reason": case.get("failure_reason"),
                },
            )
        client.flush()
        print(f"[eval] logged {len(payload['cases'])} cases to Langfuse dataset {dataset_name!r}")
    except Exception as exc:  # noqa: BLE001 -- never let tracing logging fail the run
        print(f"[eval] WARNING: Langfuse logging failed/skipped: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="SupportDesk Phase 6 black-box eval runner")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--smoke", action="store_true", help="run only the 20-case CI smoke subset")
    parser.add_argument(
        "--case", action="append", default=None, help="run only this case id (repeatable)"
    )
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    parser.add_argument("--case-timeout", type=float, default=DEFAULT_CASE_TIMEOUT)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--llm-model", default=os.environ.get("LLM_MODEL", "fake"))
    args = parser.parse_args()

    all_cases = load_all_cases()
    if args.case:
        wanted = set(args.case)
        cases = [c for c in all_cases if c.id in wanted]
        missing = wanted - {c.id for c in cases}
        if missing:
            raise SystemExit(f"Unknown case id(s): {sorted(missing)}")
    elif args.smoke:
        from smoke_subset import SMOKE_CASE_IDS

        wanted = set(SMOKE_CASE_IDS)
        cases = [c for c in all_cases if c.id in wanted]
    else:
        cases = all_cases

    run_id = args.run_id or f"run-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    print(f"[eval] run_id={run_id} cases={len(cases)} base_url={args.base_url}")

    outcomes = asyncio.run(
        run_all(
            cases,
            base_url=args.base_url,
            concurrency=args.concurrency,
            case_timeout=args.case_timeout,
            run_id=run_id,
            resume=args.resume,
        )
    )

    payload = build_run_payload(outcomes, run_id=run_id, llm_model=args.llm_model)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / f"{run_id}.json").write_text(json.dumps(payload, indent=2))
    (RESULTS_DIR / "latest.json").write_text(json.dumps(payload, indent=2))
    print(f"[eval] wrote {RESULTS_DIR / f'{run_id}.json'} and latest.json")
    print(f"[eval] metrics: {payload['metrics']}")

    publish_token = os.environ.get("PLATFORM_ADMIN_TOKEN")
    if publish_token:
        try:
            resp = httpx.post(
                f"{args.base_url}/v1/eval/runs",
                json=payload,
                headers={"Authorization": f"Bearer {publish_token}"},
                timeout=30.0,
            )
            if resp.status_code in (200, 201):
                print("[eval] published to GET /v1/eval/runs/latest")
            else:
                print(f"[eval] WARNING: publish failed: HTTP {resp.status_code}: {resp.text[:300]}")
        except httpx.HTTPError as exc:
            print(f"[eval] WARNING: publish failed: {exc}")
    else:
        print("[eval] PLATFORM_ADMIN_TOKEN not set -- skipping POST /v1/eval/runs")

    _maybe_log_langfuse_run(payload)


if __name__ == "__main__":
    main()
