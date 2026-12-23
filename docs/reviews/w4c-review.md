# Wave 4 Track C (`w4c-web`, PR #12) review

**Verdict: APPROVE** (round 1, no fix round needed from me -- Codex's one
valid finding was already fixed by the track's own follow-up commit
before I reviewed).

## Scope check
Diff touches only `web/` and `docs/DECISIONS.md` (append-only, W4C-001
through W4C-007). No backend/eval/deploy files touched. Clean.

## Items verified
All 7 items (16-22) read against the actual code on `main` first;
none were already-fixed, all required real changes. Reviewed every
diff hunk directly (apiBase.ts, pendingClient.ts, useChatSocket.ts,
useHandoffs.ts, useAuth.tsx, OnboardingChecklist.tsx, EvalPage.tsx,
client.ts, mocks/handlers/{eval,handoffs}.ts) -- each is scoped,
reasoned, and matches its item's actual requirement (e.g. item 16 keeps
the *unset* case defaulting to localhost:8000 and only resolves the
*explicitly-empty* case against window.location.origin, correctly
distinguishing the two falsy cases the finding conflates in its own
wording).

Independently re-verified in a fresh worktree (not the subagent's own):
- `pnpm run typecheck` -- clean
- `pnpm run lint` -- exit 0 (only pre-existing warning-level items plus
  one new `exhaustive-deps` warning on `HandoffDetail`'s keydown effect,
  not an error, not blocking)
- `pnpm run test` -- **63/63** Vitest
- `pnpm run e2e -- --trace off` -- **35/35** Playwright+axe, including
  the new 375px claim/resolve test (item 17) and the pre-existing
  375px/1440px/demo-tenant-switcher/onboarding-dismiss tests, all still
  green with items 19/20/21 in place
- Spot-checked fail-then-pass myself (not just taking the track's word)
  on item 21 / W4C-007 (the Codex-flagged apiKey-hash fix):
  `OnboardingChecklist.test.tsx` genuinely fails against the pre-fix
  file (`git show main:...` swapped in) -- including the Codex
  regression assertion that no localStorage key ever contains the raw
  admin key -- and passes again once the fix is restored.

## Codex review on this PR
Exactly 2 Codex comments, both already handled by the track before I
looked:
1. [P1] Raw API key used in a localStorage key name (persists
   indefinitely, recoverable later) -- valid, fixed via FNV-1a one-way
   hash (`hashApiKey`), W4C-007, with its own regression test. Confirmed
   fail-then-pass myself (above).
2. [P2] Handoff pagination cursor skips a row on equal timestamps --
   valid finding, but in `api/app/handoff/service.py` (Track A's
   scope, item 8 on the Wave 4 list already), not `web/`/`widget/`.
   Track C correctly left it alone and replied on the thread explaining
   why, rather than reaching outside its file scope. No action needed
   from Track C; Track A's own fix for item 8 covers this.

## CI
All 4 checks green on the PR's tip commit (666b539): api, web, e2e,
widget.

## Decision
APPROVE. Queued for merge after Track A and Track B land (merge order
A -> B -> C -> D, per the wave-4 prompt).
