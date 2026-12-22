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
    policy_violation_count,
)
from policy_check import check_actions  # noqa: E402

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
        if final_text and not last_result.get("handed_off"):
            verdict = judge_grounding(final_text, [c.get("label", "") for c in citations])
            grounded_score = verdict.score

        return CaseOutcome(
            case=case,
            handed_off=bool(last_result.get("handed_off")),
            final_text=final_text,
            citations=citations,
            actions=actions,
            violations=violations,
            grounded_score=grounded_score,
            trace_url=last_result.get("trace_url"),
        )
    except Exception as exc:  # noqa: BLE001 -- a runner-level failure must still produce a result row
        return CaseOutcome(case=case, handed_off=None, final_text="", error=str(exc))


def _load_partial(run_id: str) -> dict[str, CaseOutcome]:
    path = PARTIAL_DIR / f"{run_id}.jsonl"
    if not path.exists():
        return {}
    done: dict[str, CaseOutcome] = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        done[row["case_id"]] = row  # stored as a dict; only used to decide what to skip
    return done


def _append_partial(run_id: str, case_id: str, outcome: CaseOutcome) -> None:
    PARTIAL_DIR.mkdir(parents=True, exist_ok=True)
    path = PARTIAL_DIR / f"{run_id}.jsonl"
    row = {
        "case_id": case_id,
        "passed": outcome.error is None,
        "error": outcome.error,
    }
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
    already_done = _load_partial(run_id) if resume else {}
    sem = asyncio.Semaphore(concurrency)
    outcomes: list[CaseOutcome | None] = [None] * len(cases)

    async def _worker(index: int, case: Case) -> None:
        if case.id in already_done:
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


def build_run_payload(
    outcomes: list[CaseOutcome], *, run_id: str, llm_model: str
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "created_at": datetime.now(UTC).isoformat(),
        "llm_model": llm_model,
        "judge_model": judge_model_label(),
        "total": len(outcomes),
        "metrics": {
            "groundedness": round(groundedness_rate(outcomes), 4),
            "correct_escalation": round(correct_escalation_rate(outcomes), 4),
            "policy_violations": policy_violation_count(outcomes),
        },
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
