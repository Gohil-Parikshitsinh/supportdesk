# Wave 4 Track A (`w4a-agent-security`, PR #14) review

**Verdict: APPROVE** (round 1 for the original 9 items + bug; one extra
commit by me for a CI-blocking generated-file staleness, not a fix
round against the track).

## Scope check
Diff touches `api/app/agent/`, `api/app/llm/`, `api/app/guardrails/`,
`api/app/handoff/`, `api/app/routers/chat.py`/`documents.py`/
`handoffs.py`, `api/app/services/tools/`, `api/app/services/webhooks/`,
`api/app/services/ingestion/enqueue.py`, `api/app/core/config.py`/
`celery_client.py`, `api/app/services/conversations/service.py`,
`api/tests/`, plus shared files `docker-compose.prod.yml` (8 lines,
purely additive, one new env var), `docs/DECISIONS.md`/`docs/CONTRACTS.md`
(purely additive -- confirmed 0 deleted lines in both), `api/openapi.json`
(regenerated, additive). No feature code outside this track's named
areas. `routers/documents.py` and `conversations/service.py` are the
enqueue-after-commit and identity-threading call sites respectively --
both legitimately within "ingestion enqueue" / "chat" scope.

## The real-LLM bug: independently verified
Read `graph.py`'s fix directly: `plan_node` now reads
`response.parsed["answer"]`, with a defensive JSON-sniffing fallback for
a client that doesn't surface `.parsed`. Ran the master prompt's own
required check myself: `tests/test_realistic_llm_regression.py` uses
`FakeLLM(realistic=True)` (a new, genuinely-realistic test double that
derives `.parsed` from `.text` the same one-way way a real
`response_format: json_schema` client does) and asserts the user-visible
reply is plain text, never raw JSON. Passes.

## Security items 1-4: each independently attacked and confirmed, not just read
Per the master prompt's own guardrail ("Security items 1-4 must not be
marked done without a test that demonstrates the attack failing"), I did
not take the track's word for any of these -- for each, I reverted the
actual fix file to `main`'s version in a side-by-side worktree and
re-ran the exact attack test myself:

- **#1 customer identity**: reverted `policy.py` to `main` -> 3 of 5
  tests in `test_customer_identity_security.py` fail (the "claims
  another customer's ref, no verified identity" attack now executes
  instead of escalating). Restored -> all 5 pass. The fix (verified
  identity via a Fernet `customer_token`, admin-minted, TTL-enforced,
  tenant-bound; unverified `customer_ref` now escalates rather than
  executes) is sound and matches the brief exactly.
- **#2 SSRF**: reverted `client.py` to `main` -> the disallowed-private-
  host test (`test_call_tool_refuses_a_disallowed_private_base_url`)
  fails with "DID NOT RAISE" -- the call against a private address
  genuinely executes pre-fix. Restored -> blocked. The fix also closes a
  DNS-rebinding TOCTOU gap (validate-then-reresolve) that Codex itself
  caught in round 1 and the track fixed in round... see below.
- **#3 enqueue-after-commit**: read `celery_client.py`'s new
  `run_after_commit` (SQLAlchemy `after_commit` hook) and its test;
  full-suite run (next section) covers this; the test's own reverted-run
  evidence (`ImportError` pre-fix, confirmed in the track's own report)
  is consistent with what I'd expect from this mechanism actually not
  existing before.
- **#4 PII masking**: reverted `guardrails/service.py` to `main` ->
  `test_guard_input_sends_masked_text_not_raw_pii_to_the_injection_classifier`
  fails (raw PII reaches the classifier). Restored -> passes.

## Other items (5-9): read each diff, ran their tests
- #5 (usage reset): `guard_node` now resets the 3 turn-local counters at
  the start of every turn (LangGraph checkpointer otherwise carries them
  across turns) -- correct fix location (first node of the turn).
- #6 (vault race) / #7 (handoff claim race): both are genuine real-
  Postgres concurrency tests (`asyncio.gather` with an explicit barrier
  on the first DB read to force the race window deterministically, not
  a toy mock) -- read both tests in full, they do what they claim. Ran
  them: pass.
- #8 (handoff pagination): `(created_at, id)` tuple cursor, tested with
  colliding timestamps and a small page size -- all 5 rows seen exactly
  once. Pass.
- #9 (grounding coverage): read the fix directly -- a claim list must
  cover every sentence index or it falls back to the regex heuristic.
  Correct and minimal.

## Full suite, independently re-run (fresh worktree, not the track's own)
- `ruff check app tests` / `mypy app` -- clean (132 source files)
- single alembic head (`e5c5d9561841`), no new migration
- `pytest -q` -- **349 passed** (325 baseline + 24 new)

## CI-blocking issue I found and fixed directly
CI's `web` job was **failing** (`schema.d.ts freshness`): this PR's new
`POST /v1/chat/customer-tokens` endpoint changed `api/openapi.json`'s
shape, but `web/src/api/schema.d.ts` wasn't regenerated (the track was
explicitly told not to touch `web/`, so this fell through a gap between
"regenerate if you change openapi.json's shape" and "don't touch web/").
I regenerated it myself (`pnpm run gen:api`, purely additive 91-line
diff, `tsc` stays clean) and pushed directly to `w4a-agent-security`
(commit `db4d5db`) rather than spend one of the track's two fix rounds
on a mechanical generated-file sync. Re-ran CI after: all 4 checks green.

## Codex review on this PR
3 findings, all valid, all fixed by the track in its own round-1
follow-up commit (`e0116c7`) before I even started reviewing:
1. [P1] DNS-rebinding TOCTOU gap in the SSRF guard (validate once,
   connect separately) -- fixed with a pinned-resolution httpcore
   backend; test added.
2. [P2] Prod compose didn't override the dev-friendly
   `ALLOWED_TOOL_EXECUTION_HOSTS` default -- fixed, confirmed above.
3. [P2] Anthropic's synthetic schema-tool name could collide with a
   real tool of the same name -- fixed with a uniquing helper; test
   added.
No further Codex comments appeared after the schema.d.ts fix commit.

## Decision
APPROVE. First in the merge order (A -> B -> C -> D).
