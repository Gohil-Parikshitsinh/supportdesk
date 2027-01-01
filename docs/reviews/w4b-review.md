# Wave 4 Track B (`w4b-eval`, PR #13) review

**Verdict: APPROVE** (round 1).

## Scope check
Diff touches `eval/agent/`, `api/app/services/eval_scope.py`,
`api/app/routers/documents.py` (a new admin chunk-fetch endpoint --
a direct, necessary consequence of item 12's own wording: "fetch the
chunk content by ID through an admin API"), `api/app/schemas/{document,
eval}.py`, `api/app/services/documents/service.py`, `api/tests/`,
`api/openapi.json` (regenerated, additive), plus shared files
`docs/DECISIONS.md`/`docs/CONTRACTS.md` -- confirmed **0 deletions** in
both, fully append-only compliant despite being large (555 new lines,
18 W4B- entries covering 6 original items + 6 Codex review rounds).

## Independent verification (fresh worktree, not the track's own)
- `ruff check app tests ../eval/agent` / `mypy app` -- clean
- single alembic head, no new migration
- `pytest -q` (api) -- **336 passed**
- `pytest eval/agent/tests -q` -- **48 passed**
- Read every item's core fix directly (not just the track's own
  description): `eval_scope.py`'s `_field_ever_present()` correctly
  distinguishes "no matching cases" (pre-existing `0.0`/empty-list
  behavior, unchanged) from "every case predates this field" (the new
  `None`/"unavailable" sentinel) -- the two are easy to conflate and
  this doesn't. The new chunk-fetch endpoint
  (`GET /v1/documents/chunks/{chunk_id}`) follows the exact same
  RLS-via-session pattern every other read in `services/documents/
  service.py` already uses (no explicit `tenant_id` filter, same as
  `get_document`) -- consistent with this codebase's established
  tenant-isolation boundary, not a new one invented for this PR.
- Spot-verified fail-then-pass myself on item 11 (the clearest, most
  consequential logic bug): confirmed `main`'s `judge.py` literally
  contains `or not has_sources` (an unconditional auto-pass for any
  claim when zero sources exist) -- the fixed test
  (`test_factual_claim_with_no_sources_at_all_is_not_grounded`) passes
  against the current branch.
- Read the round-6 rework (`_peel_exempt_phrases`, a recursive
  phrase-boundary extractor with a content-word floor) directly --
  sound, readable, and matches its own stated purpose (a glued-on
  admission phrase with zero delimiter no longer exempts an adjacent
  real claim). Covered by the full eval test suite above.

## CI-blocking issue found and fixed directly (same as Tracks A/B's
pattern)
CI's `web` job was failing (stale `schema.d.ts`: this PR's new chunk
endpoint and nullable `EvalMetrics` fields changed `api/openapi.json`'s
shape). Regenerated myself (`pnpm run gen:api`), confirmed the 3 changed
fields (`correct_escalation`/`groundedness`/`policy_violations`,
`number` -> `number | null`, consistent with item 15's "unavailable"
fix) don't break `tsc`, and pushed directly (commit `2985d28`) rather
than spend a Track B fix round on a mechanical generated-file sync. CI
green after (all 4 checks).

## Codex review on this PR -- quota exhausted, not a content issue
The track's own report flagged that its 7th review attempt failed 3x on
Codex's side without returning a finding for the final content commit
(`8a499de`). I verified this myself rather than taking it at face
value: triggered `@codex review` again after pushing my schema.d.ts fix
(commit `2985d28`) and read the PR's persistent Codex summary comment
directly -- it now explicitly reports `"status":"failed"` for
`2985d28` with the message "You have reached your Codex usage limits
for code reviews", the same response on every one of the 5 most recent
trigger attempts (the track's 3 plus my own 2). This is a **hard usage
cap for this session, not a transient infra failure** -- retrying
further will not produce a different result, so I stopped rather than
keep burning turns on it. In its favor: 6 earlier rounds on this same
PR *did* complete successfully, every valid finding across all 6 was
fixed with test evidence and independently spot-checked by me above;
only the very last content commit's automated second opinion was lost
to the cap, and I compensated with a materially more thorough-than-usual
manual read of exactly that commit's own changes (the round-6 rework)
rather than approving blind.

## Decision
APPROVE. Second in the merge order (A -> B -> C -> D).
