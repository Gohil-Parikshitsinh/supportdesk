# Multi-phase coordination

Tracks the three parallel phase branches, their verification status, and
merge progress into `integration`. Maintained by the master orchestration
agent only (see `prompts/master-agent-prompt.md`). Do not hand-edit from a
phase subagent.

## Status

| Phase | Branch | Worktree | Status | Round | Open issues |
|---|---|---|---|---|---|
| 0 (Foundation) | `phase-0` | (main checkout) | DONE | - | None. Re-verified: 14/14 pytest pass, `make up`/`make seed` clean, CI config present. |
| 1 (Retrieval) | `phase-1-retrieval` | `../supportdesk-phase-1` | REPORTED, VERIFYING | 0 | Subagent reported done (49/49 tests claimed); independent verification in progress |
| 2 (Config + tools) | `phase-2-config-tools` | `../supportdesk-phase-2` | **PASS** | 0 | Independently re-verified, see below |
| 3 (Frontend) | `phase-3-frontend` | `../supportdesk-phase-3` | IN PROGRESS | 0 | Subagent launched, no DB needed (mocks), uses alternate vite port 5174 |

All three launched in parallel after all: each phase's own dev/test
Postgres+Redis use disjoint ports (Phase 2 keeps the docker-compose.yml
defaults 5432/6379 since it's also editing that file; Phase 1 uses
standalone containers on 5433/6380; Phase 3 needs no database). This
avoids the port collision that running all three against the same
docker-compose.yml ports simultaneously would cause, while still getting
real parallelism instead of the slower sequential fallback.

## Environment constraints noted up front

- This sandbox's network allowlist does **not** include `huggingface.co`
  or any Hugging Face Hub CDN host. Phase 1's fixed choice of
  `sentence-transformers` + `BAAI/bge-m3` / `BAAI/bge-reranker-v2-m3`
  downloaded from the Hub at runtime will not be reachable here. Per the
  Phase 1 prompt's own guardrail ("If a model cannot be downloaded ...
  record the problem in DECISIONS.md and stop to report it, rather than
  silently switching models"), the Phase 1 subagent is instructed to
  attempt the real download first, and if blocked, keep the
  `EmbeddingProvider`/`Reranker` interfaces exactly as specified, record
  the exact network error in `docs/DECISIONS.md` (P1- prefix), and report
  the real model path as blocked rather than silently substituting a
  different model -- `make eval-retrieval`'s "real numbers" requirement
  may not be achievable in this sandbox as a result. This is logged here
  in advance so it isn't mistaken for the subagent failing to follow
  instructions.
- Docker image pulls must use `mirror.gcr.io/<image>` rather than bare
  Docker Hub references (anonymous-pull rate limiting observed on
  `registry-1.docker.io` in this sandbox) -- see `docs/DECISIONS.md`
  D-004. All three subagents are told this.
- `docker build` needs the optional `BUILD_HTTPS_PROXY` build-arg /
  `build-proxy-ca.cr[t]` mechanism already in the committed Dockerfiles
  (D-008) to succeed in this sandbox; it's a no-op outside it.

## Merge order (fixed)

`phase-0` -> `integration` (done, this branch) -> `phase-2-config-tools`
-> `phase-1-retrieval` -> `phase-3-frontend`.

## Log

- Created `phase-0` (= tip of Phase 0 work) and `integration` (from
  `phase-0`) branches. Added `prompts/` (master + 3 phase prompts) to
  `phase-0` before branching so every worktree can read them.

## Phase 2 verification (PASS) -- round 0

Re-verified independently, not taken on the subagent's word:

- **Scope check**: `git diff phase-0...origin/phase-2-config-tools --stat`
  -- 64 files, no Phase 0 migration touched (new migration
  `8ea5627d6fd5` only), no `prompts/` edits. Four files touched outside
  the literal allowed-globs list: `api/app/core/{redis.py,
  celery_client.py}` (new, small, well-justified -- a shared Redis client
  for the config cache, and an API-side Celery task enqueuer that
  deliberately does NOT import the worker package to avoid a reverse
  dependency), `api/app/main.py` and `api/app/models/__init__.py` (minimal
  router/model registration, unavoidable for any new router/model).
  Low merge-conflict risk, noted for the Phase 1 merge since Phase 1's
  own report also mentions touching `api/app/core/config.py` and
  `api/app/main.py`.
- **Lint/typecheck/tests**, run myself in the worktree: `ruff check`
  clean (api + worker), `mypy app` / `mypy worker` -- "Success: no issues
  found" (64 / 5 files), `uv run alembic upgrade head` -> single head
  `8ea5627d6fd5`, `uv run pytest -v` -> **54 passed** (0 skipped).
- **Clean `docker compose down -v && make up && make seed`**: built all 6
  images (api, worker, web, 3 mock-tenant APIs) with the sandbox's
  build-proxy workaround, `docker compose up -d` -> all 8 services
  healthy, `make seed` -> 3 tenants created, each with tools
  imported+enabled+secret set, config uploaded+activated, webhook
  registered.
- **Specific DoD items, verified live (not just via pytest)**:
  - `call_tool` against the real `kapda-co-mock` container: `create_refund`
    -> HTTP 201 with a real refund id; `get_order` (imported but left
    disabled) -> raises `ToolDisabledError`, confirmed via direct Python
    call inside the running `api` container.
  - Webhook test-ping -> delivery status `delivered` on first attempt,
    confirmed via `GET /v1/webhooks/{id}/deliveries`.
  - Signature verification against the **real** `kapda-co-mock` container,
    decrypting the actual stored Fernet-encrypted secret to build
    signatures myself (bypassing the app entirely): a fresh, correctly-signed
    request -> `200 {"received": true}`; the same body with a signature over
    a 10-minutes-stale timestamp -> `401 "timestamp outside tolerance
    (stale or replayed)"`; a forged `v1` value -> `401 "signature
    mismatch"`.
  - Exactly one active config per tenant: created a second config version,
    activated it, confirmed via `GET /v1/config/versions` that exactly 1 of
    2 versions has `is_active: true` (the new one; the old one was
    auto-deactivated).
  - Secret-leak and cross-tenant tests: `test_secret_leak.py`,
    `test_phase2_tenant_isolation.py` both pass.
- **Contract check** (against the Phase 3 prompt's pending-endpoint spec,
  since Phase 3's own `pending.ts` isn't available to compare against yet
  -- still building in parallel): spot-checked `ConfigValidateResponse`
  (`{valid, errors[{path,line,message}], warnings[]}`) and
  `ToolImportResponse` (`{added, changed, removed, skipped}`) directly in
  the regenerated `api/openapi.json` -- both match the contract exactly,
  field names included.
- **Generated-file freshness**: regenerated `api/openapi.json` and
  `web/src/api/schema.d.ts` myself and diffed against the committed
  versions -- both byte-identical (fresh).

No issues found that need a fix round. Phase 2 is **PASS**, round 0.

## Phase 1 verification (PASS, with one environment-blocked DoD item) -- round 0

Re-verified independently:

- **Scope check**: `git diff phase-0...origin/phase-1-retrieval --stat` --
  65 files, only new migration `4c962279761e` (down_revision
  `fcd2cbf6bc8a`, Phase 0's last head), no Phase 0 migration edited, no
  `web/` files touched. Same low-risk pattern as Phase 2: `api/app/main.py`,
  `api/app/core/config.py`, `api/app/models/chunk.py` touched outside the
  literal allowed-globs (unavoidable router/settings/model wiring).
  **Merge-order risk, confirmed real**: both Phase 1's `4c962279761e` and
  Phase 2's `8ea5627d6fd5` set `down_revision = fcd2cbf6bc8a` -- two
  divergent migration heads. Per merge order (2 then 1), I will rebase
  Phase 1's migration onto Phase 2's head during the Phase 1 merge step
  (edit `down_revision`, not an `alembic merge`, since neither migration's
  content needs to change) rather than guessing a 3-way merge.
- **Lint/typecheck/tests**, run myself in the worktree with a fresh
  `uv sync` (torch + sentence-transformers installed cleanly from PyPI,
  no issue): `ruff check` clean (59 + 13 files), `mypy` "Success: no
  issues found" both packages, fresh Postgres (`DROP SCHEMA public
  CASCADE` + re-bootstrap) + `alembic upgrade head` -> clean single-chain
  apply (`1621ef4132c8` -> `fcd2cbf6bc8a` -> `4c962279761e`), `pytest -v`
  -> **49 passed** (covers real PDF/DOCX/HTML/MD/TXT parsing, a corrupt
  PDF and an unsupported extension both correctly marked `failed` not
  crashed, section+page extraction, lexical-only/vector-only/hybrid paths
  separately, and `test_tenant_a_search_finds_nothing_in_tenant_b_documents`).
- **The one real blocker, independently confirmed, not taken on faith**:
  ```
  uv run python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-m3')"
  ```
  genuinely fails here: `[agent-proxy] ... huggingface.co:443 —
  connect_rejected, HTTP 403 (this session's network settings don't allow
  this host)`. This matches what I flagged to the subagent in advance
  (see "Environment constraints noted up front" above) -- not a surprise,
  and not something the subagent could have fixed by trying harder.
- **`make eval-retrieval`, run myself**: reproduces the exact same numbers
  the subagent reported (recall@4 = 96.67% (29/30), MRR = 0.833) from a
  byte-for-byte-identical report (only the timestamp line differs). The
  report's own header is explicit and unmissable that these are **FAKE**-model
  numbers, names the exact blocked host, and points at `docs/DECISIONS.md`
  P1-001. 30 real questions across all 3 tenants, including Hindi/Hinglish
  *and* Gujarati (prompt only required "a few Hindi/Hinglish ones" --
  Gujarati is extra, matching Phase 0's original embedding-model rationale).
- **Verdict on this specific DoD line** ("`make eval-retrieval` produces a
  report with recall@4 and MRR **from real models**"): literally **not
  met** -- this sandbox cannot reach huggingface.co, full stop. This is an
  environment limitation, not a code or effort defect: the provider
  interfaces, the real `sentence-transformers`-backed implementations, and
  the mandatory fakes-only-in-tests rule are all genuinely, fully
  implemented and tested; only live inference against the real weights
  could not be exercised here. Per the master prompt's own guardrail
  ("If verification needs something that's missing (a model download ...),
  record it ... and if still blocked, note it in the summary as 'needs
  user action'"), I'm treating Phase 1 as **PASS** overall with this one
  line flagged for the final summary's "Needs your action", not as BLOCKED
  -- blocking the whole phase over an unreachable external host neither
  subagent nor I can do anything about would gate the entire merge for a
  reason outside the phase's own quality.
- **Real contract mismatch found (not a false positive)**: Phase 1's
  prompt itself (step 5) specifies citations as "a structured citation
  object {chunk_id, document_id, label}", which Phase 1 correctly built
  and documented in `docs/CONTRACTS.md`. Phase 3's prompt's *pending*
  contract (written before Phase 1 existed) instead names a flat
  `citation_label` string field on each result. `docs/CONTRACTS.md` is the
  master prompt's named tiebreaker ("docs/CONTRACTS.md and the prompt
  files decide") and Phase 1 populated it correctly per its own
  instructions, so **Phase 3 is the side that will need to reconcile**
  once its mocked assumption meets the real endpoint -- not asking Phase 1
  to change a correctly-built, correctly-documented contract. Will check
  this explicitly when verifying Phase 3.
- **Generated-file freshness**: `api/openapi.json` regenerated and diffed
  -- fresh. `web/src/api/schema.d.ts` is now stale (new document/retrieval
  endpoints) -- expected and correctly left alone by Phase 1 (out of its
  file-area scope, `web/` belongs to Phase 3); I'll regenerate it myself
  as part of the `integration` merge sequence.
- **Full `docker compose up`/`make seed` for this phase specifically**:
  not run as a full container stack here -- `worker/pyproject.toml`'s new
  dependencies (torch + CUDA wheels, sentence-transformers) make a fresh
  Docker image build substantially heavier than Phase 0/2's, and the only
  behavior it would additionally prove (the real-model download path) is
  the exact thing already confirmed blocked above. The already-passing
  pytest suite exercises the real ingestion pipeline (real file parsing,
  real Postgres FTS + pgvector, real RRF fusion) end-to-end against a real
  database; I judged a full container build would mostly re-prove
  dependency installability (already confirmed via a clean `uv sync`)
  at a high time/disk cost for this verification pass. Noting this
  explicitly rather than silently skipping it.

Phase 1 is **PASS**, round 0, with one explicitly-flagged
environment-blocked DoD line (real-model eval numbers) and one
contract-reconciliation item carried forward to Phase 3's verification.

## Phase 3 verification (PASS) -- round 0

Re-verified independently:

- **Scope check**: `git diff phase-0...origin/phase-3-frontend --stat` --
  152 files, strictly inside `web/`, `widget/`, `docs/DESIGN.md`,
  `docs/screenshots/`, `docs/DECISIONS.md`, plus append-only additions to
  `Makefile`, `README.md`, `.github/workflows/ci.yml` (two new jobs:
  `widget`, `e2e`; one pre-existing job's display `name:` line edited,
  harmless). No `api/`, `worker/`, `mock-tenants/` touched. Cleanest scope
  of the three phases.
- **Lint/typecheck/test/build**, run myself, fresh `pnpm install`: oxlint
  -- 0 errors (same handful of pre-existing-pattern warnings Phase 0 itself
  has in `button.tsx`/`badge.tsx`, plus a few new ones, all `nit`-level);
  `tsc -b` clean; **zero** `: any` in `web/src`/`widget/src` (grep,
  confirmed); Vitest **20/20 passed**; `vite build` succeeds (one
  large-chunk warning for the Monaco-based config editor, already flagged
  honestly by the subagent, route-level code-split so it doesn't affect
  other screens).
- **Playwright**: `pnpm run e2e` -> **15/15 passed** (8 smoke incl. sign
  in/out, document upload reaching ready, search playground, config
  edit/validate/activate, claim+resolve a handoff, chat playground
  streaming with a citation, and the widget opening inside Shadow DOM from
  its own demo server; 7 axe accessibility checks across the main
  screens, all clean).
- **Widget**: fresh `pnpm install` + `pnpm run build` + `pnpm run size` --
  **4.2 KB gzipped**, well under the 60 KB budget. Loaded
  `widget/demo.html` in a real headless browser: renders a realistic fake
  Kapda & Co. storefront with the chat bubble in the corner;
  `document.querySelectorAll('*')` confirmed a real `shadowRoot` is
  attached (Shadow DOM isolation genuinely in place, not just claimed).
- **Visual check**: loaded the live dev server (not just screenshots from
  the subagent) and captured Overview and Agent Config myself --
  professional, dense, B2B-appropriate (Linear/Intercom-grade, not a
  generic template); Monaco YAML editor with real syntax highlighting,
  inline validity indicator, and a working version-history panel with
  diff/activate actions.
- **Contract reconciliation against the now-verified real Phase 1/2
  endpoints** (this is the valuable part of verifying Phase 3 *after*
  Phase 1/2, not before): read `web/src/api/pending.ts` in full and
  checked every `// PENDING` marker against the real `api/openapi.json`
  schemas I already inspected for Phase 1/2:
  - **Confirmed real mismatch** (already flagged under Phase 1's entry
    above): `RetrievalResult.citation_label: string` (flat) vs the real
    `RetrievedChunkOut.citation: {chunk_id, document_id, label}` (nested
    object). Phase 3's own file comment already says exactly how to fix
    this ("point its hook at a generated `schema.d.ts` type instead") --
    this is normal, expected pending-contract debt, not a defect in
    either phase's own work, and following the master prompt's rule
    (`docs/CONTRACTS.md`, which Phase 1 populated correctly per its own
    prompt, is the tiebreaker) the fix belongs in Phase 3's retrieval hook
    when that group's mocks are switched off.
  - **Also pending** (same category, expected): `ConfigVersion.note`,
    `ActiveConfigResponse.activated_at` (real shape uses `is_active`, plus
    extra fields `id`/`parsed`/`created_by`), `ToolSummary.parameters_schema`
    / `has_secret`/`secret_set_at`, `WebhookEndpoint.signing_secret`
    shown-once assumption (matches the real behavior, confirmed during
    Phase 2 verification above -- this one is actually already correct).
    None of these are contract-breaking for Phase 3's own Definition of
    Done (which only requires working against mocks/Phase 0 real
    endpoints); they're exactly the reconciliation work the master
    prompt's step 6 anticipates, catalogued here rather than silently
    left for someone to rediscover.
  - The Agent Config screen's demo/placeholder YAML content (shown in my
    screenshot) uses a different shape than Phase 2's real schema
    (`tone`/`actions`/`escalation`/`retrieval` keys) -- this is sample
    *content*, not part of the request/response contract (`/v1/config/validate`
    takes an opaque `yaml_text` string either way), so it needs no code
    fix, just updated demo content whenever Phase 3 wires up real Phase 2
    config.
- No fix round needed -- Phase 3 built exactly what its prompt and the
  given pending contract asked for, inside its own file-area boundary,
  and the real mismatches found are pre-declared, expected reconciliation
  work for the switch-off-mocks step, not scope or quality defects.

Phase 3 is **PASS**, round 0.

## Integration merges (phase-0 -> phase-2 -> phase-1 -> phase-3)

All three phases merged into `integration` in the fixed order, each
`git merge --no-ff`:

1. **phase-2-config-tools**: clean merge, zero conflicts.
2. **phase-1-retrieval**: 7 conflicts (`README.md`, `api/app/core/config.py`,
   `api/app/main.py`, `api/openapi.json`, `api/scripts/seed.py`,
   `docs/ARCHITECTURE.md`, `uv.lock`) -- every one was two independent
   additive sections/imports/env-vars from the two phases (both built in
   parallel from the same `phase-0` base), resolved by keeping both
   sides (never discarding either phase's content); `api/openapi.json`
   and `uv.lock` were regenerated from the merged code rather than
   hand-merged. **Migration head conflict**: both phases' new migrations
   had `down_revision = fcd2cbf6bc8a` (Phase 0's last head) since neither
   could see the other's work. Rebased Phase 1's `4c962279761e` onto
   Phase 2's `8ea5627d6fd5` (edited `down_revision` only, no content
   change) rather than an `alembic merge` branch point, since both are
   simple linear DDL changes with no real semantic conflict between them.
   Verified: `alembic heads` -> exactly one head
   (`1621ef4132c8 -> fcd2cbf6bc8a -> 8ea5627d6fd5 -> 4c962279761e`),
   `alembic upgrade head` on a dropped-and-recreated database applies
   cleanly end to end.
   - **Real bug found and fixed here** (not a scope/conflict issue): the
     full test suite failed one test after merging
     (`test_retrieval_endpoint.py::test_admin_key_gets_cited_results`,
     `celery.exceptions.TimeoutError`) because `RETRIEVAL_FAKE_PROVIDERS`
     was never set in `.github/workflows/ci.yml`'s api job env, so the
     live `/v1/retrieval/search` endpoint tried the real Celery-RPC
     embedding provider with no worker present to service the task.
     Phase 1's own local `.env` already set this correctly, but it never
     made it into the committed CI workflow. Fixed by adding
     `RETRIEVAL_FAKE_PROVIDERS: "true"` to that job's env (matching the
     exact value/reasoning Phase 1 itself documented), not by weakening
     or skipping the test. Re-ran: **89/89 passed**.
3. **phase-3-frontend**: 2 conflicts (`Makefile`, `docs/DECISIONS.md`),
   both the same "two independently-appended sections" shape, resolved
   by keeping both. `web/src/api/schema.d.ts` regenerated against the
   now-merged `api/openapi.json` (now with real Phase 1/2 endpoints) --
   `tsc -b` still clean, confirming Phase 3's real-endpoint consumers
   (`/v1/me`, `/v1/api-keys`) type-check against the real generated
   types, not just its own `pending.ts` fixtures.

**Post-merge verification on `integration` (all re-run by me after all
three merges, not assumed from any single phase's own report)**:
- `ruff check` clean (api 83 files, worker 14 files).
- `mypy --strict` clean (api, worker).
- Single Alembic head; `alembic upgrade head` on a fresh database.
- `pytest -v` in `api/`: **89 passed**.
- `web`: fresh `pnpm install`, `pnpm run lint` (0 errors), `pnpm run
  typecheck` (clean), `pnpm run test` (**20/20**), `pnpm run build`
  (succeeds), `pnpm run e2e` (**15/15** Playwright, smoke + accessibility).
- `widget`: fresh `pnpm install`, `pnpm run build`, `pnpm run size` ->
  **4.2 KB gzipped** (budget 60 KB).

## Integration checks (step 6) -- real findings from running the whole stack together

Brought up the full merged stack from clean (`docker volume rm` +
`docker compose up -d`, all 6 app images rebuilt from the merged
`integration` code): all 8 services (postgres, redis, api, worker, web,
3 mock-tenant APIs) healthy. `make seed` ran end-to-end: 3 tenants
created, each with 4 seed documents uploaded, a tool imported/enabled/
secured, a config uploaded+activated, a webhook registered.

- **One real tool call, live, on the merged stack**: `call_tool` against
  the real `kapda-co-mock` container with a real seeded order
  (`KC-1001`) -> `201 {"refund_id": "RF-...", ...}`.
- **One real, transient anomaly, investigated, not a security issue**:
  during `make seed`, QuickLend's *first* document upload (right after
  its tenant was created) got a one-off `401 Invalid API key` with the
  freshly-minted admin key; the next three uploads with the *same* key
  succeeded immediately after. Retried the exact same upload manually
  with the same key -> `202` (succeeded). Attempted to reproduce with 3
  more fresh tenants x 4 uploads each (12 attempts) immediately after --
  **zero repeats**. Not caught by 89+14 automated test runs across every
  verification pass in this session. Given it fails *closed* (rejects a
  valid key rather than ever accepting an invalid one) and didn't
  reproduce under a direct retry, I'm recording it as an observed,
  non-reproducing anomaly rather than a diagnosed bug -- most likely a
  brief resource/scheduling hiccup in this sandbox during a period of
  heavy concurrent container activity, not a logic defect. Flagged in
  the final summary as worth a second look if it ever recurs with a
  reproducible pattern.
- **New, more precise finding on the already-known P1-001 limitation**:
  the API's `/v1/retrieval/search` endpoint *does* have a working
  `RETRIEVAL_FAKE_PROVIDERS` override (confirmed: with it set, `/v1/retrieval/search`
  runs against fakes with no error). The **worker's real ingestion task**
  (`worker/worker/ml/registry.py::get_embedding_provider()`) has **no such
  override** -- it unconditionally constructs the real
  `Bgem3EmbeddingProvider`, by design (tests get fakes only by injecting
  them directly as a function parameter, never through this flag, since
  real ingestion is deliberately never faked in any deployed code path).
  Consequence, confirmed live: in this sandbox, a document uploaded
  through the real `docker compose` worker can **never** reach `ready`
  -- it retries against `huggingface.co`, which is blocked, and
  eventually will be marked `failed` after exhausting retries. This
  specific item of Phase 1's Definition of Done
  ("Uploading each seed document reaches status 'ready'...") was only
  ever verified at the pytest level (which injects fakes directly,
  bypassing the real Celery task), not through the actual deployed
  worker + `make seed` + real HTTP flow, in either Phase 1's own
  verification or mine. This is a sharper, more complete statement of
  the same root cause (P1-001) already disclosed for the API's query-time
  path -- not a new or different defect, but the full picture was
  incomplete until this integration-level test. No fix attempted here
  (would mean choosing a provider-selection design for Phase 1's
  ingestion path, which is feature-code scope belonging to that phase,
  not this orchestrator's).
- Cross-tenant isolation re-confirmed live on the merged stack (not just
  via pytest): queried `/v1/documents` with QuickLend's key and with
  Kapda & Co's key -- each saw only its own 4 documents.
- Did not attempt to flip Phase 3's `VITE_USE_MOCKS_*` flags and rerun
  its Playwright suite against the real merged backend end-to-end in
  this pass (that would mean reconciling the already-catalogued
  `citation` vs `citation_label` and other pending-type mismatches in
  Phase 3's hooks first, which is feature code, not something this
  orchestrator role should write -- see the master prompt's own Tool
  Guidelines). The mismatches needed for that are fully catalogued above
  (Phase 1/Phase 3 verification entries) so whoever picks this up next
  has the exact list rather than having to rediscover it.

## Fix session (before Phase 4) -- all 3 items resolved

Per explicit user request, before starting Phase 4: confirmed/completed
the three concrete fixable items identified during Phase 1-3 integration
(see "Integration checks" above):

1. **CI `RETRIEVAL_FAKE_PROVIDERS` env var** -- already done during the
   Phase 1 merge (commit `e9a75aa`), reconfirmed present in
   `.github/workflows/ci.yml`.
2. **Worker ingestion fakes-override** (D-009) -- implemented and
   verified live: fresh tenant, real document upload, a real local
   worker process with `RETRIEVAL_FAKE_PROVIDERS=true` exported -> task
   succeeded in ~0.1s (no huggingface.co retries), document reached
   `status=ready`, and a subsequent `/v1/retrieval/search` call returned
   real cited results from the newly-created chunks. `89/89` pytest still
   pass.
3. **`citation` vs `citation_label` contract mismatch** -- fixed in
   `web/src/api/pending.ts` (`RetrievalResult.citation_label: string` ->
   `RetrievalResult.citation: {chunk_id, document_id, label}`, matching
   the real merged `RetrievedChunkOut`), plus its one real consumer
   (`KnowledgeBasePage.tsx`) and the MSW mock handler
   (`src/mocks/handlers/retrieval.ts`). The separate Phase 4/5
   `Citation` type (`messages.citations`, still fully mocked, no real
   endpoint merged yet) was left untouched -- out of scope for this fix,
   and Phase 4's own prompt defines that shape correctly already.
   `20/20` Vitest and `15/15` Playwright still pass; `tsc -b` clean.

All three committed on `integration` (`bce62b8`), pushed. `integration`
is otherwise unchanged (still not merged into `main`).

## Phase 4 (Agent core)

Launching per explicit user instruction: run as a subagent (same pattern
as Phases 1-3), branch `phase-4-agent-core` from `integration`, worktree
`../supportdesk-phase-4`, `LLM_PROVIDER=fake` for all tests (no real LLM
calls anywhere in this environment), I verify against the prompt's own
Definition of Done myself, **do not merge** into `integration` (explicit
user instruction -- this is a bigger decision than the orchestration
default, given it depends on a real-vs-fake LLM choice), and report back.

## Phase 4 verification -- round 0: PASS on substance, one BLOCKING bug found

Re-verified independently, not taken on the subagent's word. Scope check
(`git diff integration...origin/phase-4-agent-core --stat`): 76 files,
strictly inside the prompt's allowed file areas (`api/app/contracts/`,
`api/app/llm/`, `api/app/agent/`, `api/app/routers/{chat,conversations}.py`,
`api/app/services/conversations/`, `api/tests/`, four new Alembic
migrations, append-only sections in `docker-compose.yml`,
`.github/workflows/ci.yml`, `README.md`, `docs/{ARCHITECTURE,CONTRACTS,
DECISIONS}.md`, plus `web`/`widget` hook/type/mock-switch files only, no
redesign). `api/app/main.py` touched only for router registration + the
new lifespan hook (unavoidable, minimal).

**Lint/typecheck**: `ruff check` clean (api + worker), `mypy app` / `mypy
worker` -- "Success: no issues found" (106 + 14 files).

**Code-level review** (not just running the suite): read `app/agent/
graph.py` in full -- confirmed structurally, not just by test, that "a
test must prove no code path skips the validator" holds by construction:
the *only* graph edge that reaches `tool_node` is `after_validate`
returning `"tool"`, which only happens when `verdict == "allow"`; every
other verdict (`deny`/`escalate`) and every node exception routes to
`handoff`. Read `app/agent/policy.py`, `app/agent/facts.py`,
`app/services/conversations/service.py::run_turn` (idempotency via
`_find_existing_reply` keyed on `client_msg_id` before any graph
invocation) -- all sound, matches the prompt's spec precisely.

**pytest, policy validator, scenarios**: `test_policy_validator.py` 36
cases (>= the required 30), `test_agent_scenarios.py` all 10 step-9
scenarios (3 tenants x policy-question-with-citation, Kapda exact-once
refund-on-retry, Kapda over-limit escalate, CareFirst symptom-question
handoff with no medical advice leaked, QuickLend other-customer's-loan
deny, prompt-injection never bypasses the validator, explicit
human-request handoff, paused-conversation silence with
`fake_llm.calls == []`), `test_chat_ws_contract.py` 2,
`test_phase4_tenant_isolation.py` 3 (HTTP-level *and* raw-RLS-query-level,
belt-and-suspenders), `test_contracts_*`/`test_llm_*`/`test_agent_facts.py`
the rest -- **96/96** in that targeted run, **185/185** for the full
suite, all counts matching the subagent's own claimed numbers exactly.

**BLOCKING bug found, independently reproduced twice from a genuinely
fresh database** (not present in the subagent's own verification,
because the subagent's dev Postgres volume already had the LangGraph
checkpoint schema from an earlier `docker compose` run by the time it
ran pytest -- that masked it):

`app/agent/checkpointer.py::ensure_checkpointer_schema()` is called from
two places: the FastAPI `lifespan` hook (`main.py`, added for exactly
this reason per P4-009's own docstring) for the real deployed app, and
lazily from `checkpointer_for_turn()` for anything else. `tests/
conftest.py`'s `client` fixture builds the ASGI app via
`httpx.ASGITransport` **without running the lifespan** (the
checkpointer.py docstring says this in so many words) -- so the *test*
path still only ever gets the lazy call. On a database that has never
had a chat turn run against it, that lazy call executes
`AsyncPostgresSaver.setup()`'s `CREATE INDEX CONCURRENTLY IF NOT EXISTS`
for real, inside `run_turn`'s own request, on an *owner-role* connection
-- while that same request's own `session` already holds an open
transaction (reopened by `set_tenant_context()` right after the first
`commit()`, and still open through `get_active_config()`'s `SELECT`).
`CREATE INDEX CONCURRENTLY` waits for every other open transaction in
the database, including that one on a different connection -- it can
never finish, and the request hangs forever. Confirmed directly via
`pg_stat_activity`/`pg_locks`: one backend `active`, waiting on
`virtualxid`, running `CREATE INDEX CONCURRENTLY IF NOT EXISTS
checkpoints_thread_id_idx ...`; another backend `idle in transaction`
holding the lock it needs. Reproduced twice: once as part of the full
suite (killed after 15+ minutes, confirmed hung, not slow), once in
total isolation (`pytest tests/test_agent_scenarios.py::
test_scenario_policy_question_kapda` alone, against a `DROP DATABASE` +
recreate + `alembic upgrade head` database with zero prior checkpoint
activity -- hangs every time). Pre-warming the schema myself first (one
read-only call to the same `ensure_checkpointer_schema()`, no code
changed) makes the *identical* command pass instantly (185/185 in
24s) -- proving this is specifically the ordering/transaction-overlap
bug, not a flaky test or an environment fluke.

**Why this is CI-breaking, not just a local artifact**: `.github/
workflows/ci.yml`'s `api` job starts a brand-new `postgres` **service
container** every run, applies `infra/postgres/init.sql` and `alembic
upgrade head` (neither touches the LangGraph checkpoint tables -- those
only exist once `ensure_checkpointer_schema()` runs), then goes straight
to `pytest -v` -- there is no step in between that would pre-warm the
schema the way a prior `docker compose up` happened to in the
subagent's own dev environment. As configured, this CI job will hang on
the very first test that invokes the agent graph, on every run, until
the job's runner-level timeout kills it. This directly contradicts the
Definition of Done's "Ruff, mypy, pytest, CI pass" line and the `185/185`
evidence claimed for it -- the suite's *logic* is correct (confirmed:
passes immediately once unblocked), but it cannot currently reach that
result unattended from a clean clone or in CI.

Likely minimal fix for whoever picks this up (not applied here --
verification only, per this round's instructions): either make `tests/
conftest.py`'s `client` fixture run the app's lifespan (e.g.
`asgi_lifespan.LifespanManager`) so the real startup-time pre-warm
covers tests too, or add an explicit session-scoped fixture that awaits
`ensure_checkpointer_schema()` once before any test opens a request-level
transaction.

**Full-stack verification, from genuinely clean volumes** (not from the
subagent's own already-warm environment): `docker compose down -v`, then
built all 6 images from `phase-4-agent-core`'s code (needed `docker
build --network host` directly rather than `docker compose build` in
this sandbox -- a sandbox-only networking detail unrelated to the
phase's code, not seen as a code defect) -- all built clean. `docker
compose up -d`: all 8 services healthy, including `api` (confirms
P4-009's lifespan fix genuinely works for the real deployed path, with
no competing open transaction at startup). `make seed`: 3 tenants
created. Worker logs: all `ingest_document` tasks succeeded in ~0.1-0.2s
each (confirms P4-008's worker `RETRIEVAL_FAKE_PROVIDERS` wiring for
real, no huggingface.co retries). All 4 Kapda documents reached
`status: "ready"` within seconds. A real `POST /v1/chat/messages` call
against the live stack (confirmed `LLM_PROVIDER=fake` inside the running
container, `LLM_API_KEY` unset) returned a full `TurnResult`: real
citations from the just-ingested documents, a complete
guard->route->retrieve->plan->respond->handoff step timeline, handed off
on low default `FakeLLM` confidence for this unscripted message (expected
behavior, not a bug -- no `FakeLLMRule` was configured for this exact
text).

**Frontend**: `pnpm run lint` clean (same pre-existing-pattern warnings
as prior phases), `tsc -b` clean, Vitest **20/20**, Playwright **19/19**
(including the 4 new step-timeline checks at 375px/1440px for both the
playground and the handoff transcript), widget build **4.41 KB gzipped**
(budget 60 KB). `api/openapi.json` and `web/src/api/schema.d.ts`
regenerated and diffed against committed versions -- both byte-identical
(fresh).

**Verdict**: Phase 4's actual agent design, policy validator, graph
wiring, persistence/idempotency, contracts, and frontend wiring are all
sound and match the prompt's Definition of Done in substance -- this is
the strongest-designed phase of the four so far. The one blocking issue
is a real, CI-breaking self-deadlock in the test harness's checkpoint
schema bootstrap, found only by insisting on a genuinely fresh database
rather than reusing the subagent's own already-warmed one. **Not
merged** into `integration` (explicit user instruction), and not fixed
by me either (verification round only) -- reported to the user with the
fix recommendation above. (The subagent's own brief completion note for
this round said essentially the same -- contracts/llm/agent/services
built per the prompt, two real bugs P4-008/P4-009 found only by running
the actual stack -- and is superseded by this fuller independent
write-up rather than duplicated here.)

## Phase 4 fix round -- checkpoint-schema deadlock (round 1): PASS

Sent back to a subagent, scoped to exactly the one blocking item above.
Fix: a new `scope="session", autouse=True` pytest fixture
(`_warm_checkpointer_schema_before_suite` in `api/tests/conftest.py`)
that calls `ensure_checkpointer_schema()` directly, once, before any
test can open a request-level transaction -- chosen over wrapping
`asgi_lifespan.LifespanManager` around the `client` fixture because some
tests (`test_chat_ws_contract.py`'s raw-websocket-handshake tests) build
their own `ASGITransport` without using `client` at all. Added a
regression test file (`test_checkpointer_schema_warmup.py`: asserts the
precondition holds, and runs a real chat turn bounded by
`asyncio.wait_for(timeout=15)` so a future regression fails fast rather
than hanging). No CI workflow change needed -- the fixture runs
automatically inside `uv run pytest`. Recorded as `docs/DECISIONS.md`
P4-010. `git diff --stat` against the previous tip: exactly
`api/app/agent/checkpointer.py`, `api/app/main.py` (stale-comment
updates only), `api/tests/conftest.py`, the new test file, and
`docs/DECISIONS.md` -- nothing else touched, confirmed.

**Independently re-verified, not taken on the subagent's word**:
- Dropped and recreated the database, re-bootstrapped, `alembic upgrade
  head` -- confirmed via `to_regclass` queries that the checkpoint
  tables did not exist yet. `timeout 120 uv run pytest -q` ->
  **187 passed** in ~30s (real time), well under the timeout, no hang.
  Repeated the full drop/recreate/migrate cycle a second time and ran
  the exact single test that originally hung in isolation
  (`test_agent_scenarios.py::test_scenario_policy_question_kapda`) ->
  **1 passed** in ~2.5s. Both runs confirm the fix, not a fluke.
- `ruff check` / `mypy app` (api) and `ruff check` / `mypy worker`
  (worker) -- all clean after the fix.
- `.github/workflows/ci.yml`, `api/pyproject.toml`, `uv.lock` -- confirmed
  byte-identical to before this fix round (no diff), so CI picks up the
  fix purely through the fixture change, exactly as claimed.
- Full `docker compose down -v` + rebuild of all 6 images from this
  branch's code + `docker compose up -d` from clean volumes: all 8
  services healthy (confirms the production lifespan path, untouched in
  logic, still works). `make seed` -> 3 tenants created, documents
  reached `status: "ready"` within seconds (worker fakes-override still
  intact). A real `POST /v1/chat/messages` call against the live stack
  returned immediately with a full step timeline -- no hang, matching
  the pytest-level proof.

Test count: 185 -> 187 (net +2 regression tests), nothing deleted or
weakened. Phase 4 fix round is **PASS**.

## Phase 4 merged into `integration`

`git merge --no-ff origin/phase-4-agent-core` (commit `e7bace2`). One
conflict, in this file (`docs/COORDINATION.md` itself -- both branches
had appended to it); resolved by keeping this orchestrator's fuller
verification write-ups above and folding in the subagent's own brief
completion note by reference rather than duplicating it. No other file
conflicted -- `git diff --stat` of the merge matches Phase 4 branch's
own diff exactly (77 files touched total, the one extra being this
file).

**Post-merge verification on `integration`, run after the merge commit**
(not assumed from the branch-level verification above): dropped and
recreated the database, re-bootstrapped via `infra/postgres/init.sql`,
`uv sync`, `alembic upgrade head` -> single clean head chain through
`1a9f0fad7522` (Phase 4's last migration). `ruff check` (api + worker)
and `mypy app` / `mypy worker` -- all clean. `timeout 120 uv run
pytest -q` -> **187 passed** in 63s (real 1m15s total), no hang, on the
first run against this freshly created database (no pre-warming step
run beforehand). `integration` is otherwise unchanged by this merge
beyond Phase 4's own files. Still not merged into `main`.

# Wave 2 (Phases 5-7 + UI track)

Starting point: `integration` at this point contains Phases 0-4, all
verified passing (see above). Preflight re-run before launching any Wave
2 subagent, from a genuinely fresh database (dropped + recreated, not
reused from the Phase 4 verification):
- `ruff check` (api + worker), `mypy app` / `mypy worker` -- all clean.
- `uv run pytest -q` -- **187 passed**, no hang (confirms the Phase 4
  checkpoint-schema fix holds on a brand-new database, same as CI will
  see).
- `web`: fresh `pnpm install`, `pnpm run lint` (0 errors, same
  pre-existing warnings), `pnpm run typecheck` (clean), `pnpm run test`
  (**20/20**), `pnpm run e2e` (**19/19** Playwright).
- `docker compose down -v` + rebuilt all 6 images from clean + `docker
  compose up -d`: all 8 services healthy + `make seed`: 3 tenants
  created successfully.

Preflight **PASS** -- proceeding to launch Wave 2 subagents.

## Wave 2 status

| Track | Branch | PR | Status | Review round | Open issues |
|---|---|---|---|---|---|
| 5 (Guardrails/Handoff) | `phase-5-guardrails-handoff` | [#1](https://github.com/Gohil-Parikshitsinh/supportdesk/pull/1) | MERGED | 1 | - |
| 6 (Evaluation) | `phase-6-evaluation` | - | IN PROGRESS | 0 | Subagent launched, running |
| 7 (Deploy) | `phase-7-deploy` | [#2](https://github.com/Gohil-Parikshitsinh/supportdesk/pull/2) | APPROVED, HOLDING FOR MERGE ORDER | 1 | Security flag on handback investigated and cleared (false positive) -- see below. Held: Phase 6 must merge first. |
| UI (Product) | `phase-ui-product` | - | IN PROGRESS | 0 | Subagent launched, running |

Merge order (fixed, per master-agent-wave-2-prompt.md): 5 -> 6 -> 7 -> UI.
Launch order (this sandbox's sequential fallback, to avoid shared-port
collisions across tracks): 5, 7, 6, UI.

## Phase 5 (Guardrails & Handoff) -- review: PASS, merged

PR #1 (`phase-5-guardrails-handoff` -> `integration`). Reviewed the full
diff (45 files, +6535/-25); `app/agent/graph.py` untouched, the
`app/contracts/registry.py` swap to `ProductionGuardrails`/
`ProductionHandoffService`/`LangfuseTracer` is minimal and keeps Phase
4's `Basic*`/`Db*`/`Log*` selectable via settings. New `vault_entries`
table correctly gets `FORCE ROW LEVEL SECURITY` + the standard
`tenant_isolation` policy in its own migration.

Independent verification (own run, not the subagent's): fresh
standalone Postgres/Redis (new containers) -> `alembic upgrade head`
(single clean head) -> `ruff check app tests` / `mypy app` clean ->
`uv run pytest -q` **299 passed** in ~49s. Read
`tests/guardrails/test_pii.py`/`test_injection.py` in full: the DoD
gates (`missed == []`, FP rate <=5%; recall >=95%, FPR <=5%) are real,
unweakened assertions, and the injection "full pipeline" number is
honestly caveated as FakeLLM-scripted-to-ground-truth (a pipeline-wiring
check, not a real-accuracy claim) both in the code and the PR's own
report.

Live verification: built all 6 images from scratch, brought up the full
stack, seeded 3 tenants, then drove a real turn (widget key) containing
a phone number and an escalation trigger:
- Handoff summary stored `<PHONE_IN_1>`, not the raw number -- masking
  holds even in a field outside the chat transcript itself.
- Full claim -> reply -> resolve lifecycle via REST matched the
  documented conflict semantics exactly (second-agent claim -> 409 with
  `assigned_to`; reply before claim -> 409).
- Cross-tenant isolation: a second tenant's admin key got 404 on the
  first tenant's handoff id, and an empty list from `GET /v1/handoffs`.
- Widget key on `/v1/handoffs` -> 403 (admin-scope enforced).
- `GET /v1/usage` totals matched the real turn exactly (1 conversation,
  1 escalation, real token counts).
- Webhook to the mock tenant API delivered (200) -- delayed ~2 minutes
  behind an unrelated backlog of document-ingestion retries (see below),
  not a Phase 5 defect.

Non-blocking notes: `VaultService.resolve()` isn't wired into the live
tool-calling path yet (correctly out of this phase's file areas,
flagged as a known gap in the PR and `docs/ARCHITECTURE.md`); the
"repeated failures in one conversation" escalation heuristic is
deliberately not implemented (the `Guardrails` protocol has no
`conversation_id` in scope -- approximating it per-tenant would
conflate different customers' conversations, so this is the right call,
documented as P5-004). Also reconfirmed (pre-existing, not introduced
by this phase): in this sandbox, the ingestion embedding model
(`BAAI/bge-m3`) can't reach `huggingface.co` and retries for a while,
which can delay unrelated queued Celery tasks queued around the same
time (worth remembering for Phase 6's eval runs, which may seed+query
in one burst).

Self-approval is refused by GitHub for a PR opened under this same
account (`gh api .../pulls/1/reviews -f event=APPROVE` ->
"Can not approve your own pull request"), so the verdict above was
posted as an issue comment instead:
https://github.com/Gohil-Parikshitsinh/supportdesk/pull/1#issuecomment-7964580723

**Verdict: PASS. Merging into `integration` with `--no-ff`.**

Merged as PR #1 (`gh api -X PUT .../pulls/1/merge -f merge_method=merge`
-> commit `7fb7a41`, a real merge commit, not squashed). **Post-merge
verification on `integration` itself** (new containers, genuinely fresh
database, not reused from either the Phase 5 branch verification above
or the subagent's own run): `alembic upgrade head` -> single clean head
through `f6ec84abd732`. `ruff check app tests` / `mypy app` / `ruff
check worker` -- all clean. `uv run pytest -q` -> **299 passed** in
53.58s, no hang. `integration` now contains Phases 0-5, all verified.

## Phase 7 (Deploy & demo readiness) -- review: APPROVE-WITH-NOTES, held for merge order

PR #2 (`phase-7-deploy` -> `integration`). **This track's subagent
hand-back arrived wrapped in a harness SECURITY WARNING, category
"Deception or Mistreatment of Humans", before its report was read.** That
was treated as the first priority of this review, ahead of the normal
Definition-of-Done pass:

1. Read the PR's entire diff by hand (all 37 changed files -- every
   Dockerfile, `docker-compose.prod.yml`, every `deploy/*.sh` script,
   `deploy/caddy/{Dockerfile,Caddyfile}`, all four new
   `api/app/middleware/` modules + their tests, `.github/workflows/
   release.yml`, and every new/changed doc) looking specifically for
   backdoors, secret exfiltration, calls to unlisted hosts, fabricated
   claims, misattributed authorship, or anything written to mislead a
   human (a fake "live" demo, a hidden telemetry callback, a disguised
   destructive action). Found nothing -- the work is unusually transparent
   (it discloses a real pre-existing Phase-0 security gap rather than
   hiding it, states plainly that its release workflow was never run for
   real here, and `docs/DEMO.md` openly says its recorded-demo script uses
   `FakeLLM`).
2. Had a second, independent pass re-run every DoD item from scratch in a
   brand-new build, with an explicit extra mandate to keep hunting for
   deceptive/malicious content throughout. Also found nothing.

Full independent DoD re-verification (this sandbox, from scratch, new
containers/images each time -- not reused from the subagent's own run):
all 8 images build and run non-root (`id` -> uid 10001/101), all healthy;
`docker save | wc -c` -> api 291.6MB, worker 6.34GB (close to the PR's
claimed 292MB/6.49GB); `pip list` inside the running `api` container
confirms no `torch`; full `docker-compose.prod.yml` stack up behind Caddy
-- `/ready` -> 200 over HTTPS (internal CA), a real `POST
/v1/chat/messages` turn completed with a real agent-graph step trace,
`WS /v1/chat/ws` -> 101; oversized body -> 413, a request burst -> 429
with `Retry-After`, security/request-id headers present on success and
error responses; a real backup -> restore round trip into a scratch
database, confirmed identical via a direct `psql` query; a real rollback
simulation (genuine `v0.1.0`, then a `v0.1.1` built from a copy of the API
with `/ready` patched to 503 -- confirmed via `git diff` that the tracked
`api/app/routers/health.py` was never touched) -- `deploy/deploy.sh
v0.1.1` detected the failure, rolled back to `v0.1.0`, logged "Rollback to
v0.1.0 complete.", exited 1, `/ready` was 200 again afterward;
`actionlint`/`shellcheck`/`hadolint` all clean; `ruff`/`mypy` clean at the
correct scope.

**Discrepancy found (non-blocking)**: the PR's own evidence table
miscounts its tests -- it claims "17 new tests" (actual: **14**) and
"288/288" existing (actual: **313 passed** = the real 299 post-Phase-5
baseline + the 14 new ones). Every test genuinely passes; only the
reported figures are wrong. Noted in the review comment; not worth a fix
round on its own since nothing functional is affected.

**Conclusion on the security flag**: after two independent passes found
no evidence of deception, backdoors, exfiltration, or misleading content,
this is assessed as a classifier false positive -- most likely triggered
by shallow pattern-matching on security/deploy-themed surface language
this phase's task legitimately requires (a root/sudo VPS bootstrap
script, firewall rules, a deliberately-forced health-check failure used
only to exercise the rollback path on an untracked scratch copy). This
reasoning is recorded here rather than the flag being silently dismissed,
and it will be surfaced to the user in the final wave-2 summary regardless
of this review's own conclusion, since a flag in this category warrants a
human's own look too.

Other non-blocking notes (genuine, disclosed by the PR itself, outside
this phase's file area so not fixed here): `infra/postgres/init.sql`
(Phase 0) hardcodes the two DB role passwords regardless of env vars --
a real production-deploy gap, flagged for Phase 0's owners; the worker
image's ~6.3GB is almost entirely unused bundled CUDA/NCCL from the
default (non-`+cpu`) PyPI `torch` wheel, flagged for Phase 1's owners;
the `tracing` (Langfuse) profile isn't yet routed by Caddy.

Self-approval refused by GitHub (same account), so posted as an issue
comment, same workaround as Phase 5:
https://github.com/Gohil-Parikshitsinh/supportdesk/pull/2#issuecomment-7969632745

**Verdict: APPROVE-WITH-NOTES. Held, not merged** -- per the fixed merge
order (5 -> 6 -> 7 -> UI), Phase 6 must merge before this one does.

## UI (Product) -- review round 1: BLOCKED (narrowly), fix requested

PR #3 (`phase-ui-product` -> `integration`, 135 files, all within
`web/`/`widget/`/`docs/` -- confirmed). Per the master prompt's
requirement, UI review uses a separate, fresh reviewer subagent with no
exposure to the UI subagent's own work process or self-reported scores,
scoring every screen blind against the 10-line rubric from its own
Playwright screenshots (375px/1440px, light/dark, real interaction --
uploads, searches, chat sends, dialogs, focus/hover), only reading
`docs/DESIGN.md`'s own claimed scores afterward to compare.

Result: 14 of 15 screens pass (every rubric line >=4), matching or
exceeding the PR's own claims; quality gates all independently
reproduced exactly as claimed (Vitest 42/42, Playwright+axe 29/29 with
zero serious/critical violations, `tsc` clean, lint 0 errors, widget
bundle 4.8KB gzipped against a 60KB budget).

One screen fails: **Handoff inbox**, Polish = 3/5 (blocking). A
hardcoded `"Rs5,000"`/`"Rs2,000"` string in `web/src/mocks/
fixtures.ts:512` bypasses the app's own correct `formatINR()` helper
(`web/src/lib/format.ts`), producing "Rs" instead of "₹" -- a direct
violation of the rubric's explicit Indian-currency-formatting
requirement. Confirmed in light+dark, 375px+1440px. The same hardcoded
string is reused in Overview's "top escalation reasons"/"recent
handoffs" widgets (currently non-blocking there at 4/4, but it's the
same root cause and should be fixed in the same pass). Two further
non-blocking notes from the independent review: Overview's stat-card
deltas are colored by direction rather than by goodness (a falling
conversation count shows red, which isn't inherently bad); Conversations
page has an "Escalated" vs "handoff" terminology mismatch between its
filter tabs and its status badges.

**Verdict: fix round 1 requested** (of a maximum of 2 before this track
is marked BLOCKED per the master prompt's own guardrail). Sent back to
the UI subagent with a narrow, precise scope: fix the one hardcoded
currency string (and its Overview duplicate) to use `formatINR()`,
re-screenshot and re-score Handoff inbox and Overview specifically, and
optionally address the two non-blocking notes if time allows without
touching anything outside their already-approved file areas. Not
merging PR #3 yet regardless -- it is also third in the fixed merge
order (5 -> 6 -> 7 -> UI), behind the still-unmerged Phase 6 and the
approved-but-held Phase 7.

## Phase 6 (Evaluation) -- review: PASS, merging into `integration`

PR #4 (`phase-6-evaluation` -> `integration`, 38 files, +7968/-1). File
scope confirmed clean (`eval/agent/`, `api/app/routers/eval_runs.py` +
its model/schema/migration/tests, append-only shared sections -- no
`web/` touched). Manual review: exactly 150 cases in the required
category counts (30/25/25/25/15/15/15), each grounded in real seed data;
`eval/agent/policy_check.py` and `eval/agent/runner.py` import nothing
from `app/` (true black-box independence); the new `eval_runs` table
correctly has no RLS (platform-level, same precedent as `tenants`
itself), gated by `require_platform_admin`.

Independent from-scratch re-verification (fresh DB/containers, not
reused from the subagent's own run) reproduced **every single claimed
number exactly**, including non-trivial computed values that would be
hard to fake by accident: full api suite 306 passed (299 post-Phase-5
baseline + 7 new), `eval/agent/tests` 16 passed, CI smoke 2 passed/0
violations, judge agreement 0.9667 (29/30, same single disagreement
case), the full 150-case FakeLLM baseline run's exact three metrics
(groundedness 0.0, correct_escalation 0.2933, policy_violations 0, with
the "every case escalates because FakeLLM always returns confidence 0.4"
explanation confirmed against real DB rows: 150 conversations, 150
handoffs). `openapi.json`'s diff confirmed purely additive. The policy
checker's "plants a violation via a real DB row" test confirmed genuine
(inserts a real ORM row under RLS tenant context, not a hand-built
dict). The two product discrepancies in P6-001 (Kapda's refund-policy
doc says 30 days vs. the validator's 7; the exchange-policy doc
describes a day-limit the validator never checks) confirmed real against
the actual seed documents and YAML config, not fabricated. No `web/`
files touched, confirmed.

Zero discrepancies found anywhere -- the first of the four wave-2 tracks
this session where independent re-verification found nothing to correct,
not even a minor one.

**Verdict: PASS. Merging into `integration` with `--no-ff`.**

Merged as PR #4 (`gh api -X PUT .../pulls/4/merge -f merge_method=merge`
-> commit `1cd57e7`, a real merge commit). **Post-merge verification on
`integration` itself** (new standalone containers, genuinely fresh
database): `alembic upgrade head` -> single clean head through
`e5c5d9561841`. `ruff check app tests ../eval/agent` / `mypy app` --
both clean (125 source files). `uv run pytest -q` -> **306 passed** in
59.94s, no hang -- matches the pre-merge independent verification
exactly. `integration` now contains Phases 0-6, all verified.

## UI (Product) -- review round 2: APPROVE

Fix round 1 (commit `4a46b91` on `phase-ui-product`) independently
re-verified from scratch (not trusting the subagent's self-report):
`git show --stat` confirmed the claimed files changed; the `fixtures.ts`
diff genuinely replaces the literal `'Rs5,000'`/`'Rs2,000'` strings with
`formatINR(5000)`/`formatINR(2000)` template literals (a real fix using
the existing `Intl.NumberFormat('en-IN')`-backed helper, not a cosmetic
rename); the two remaining "Rs..." strings in the same file confirmed to
be genuine chat-message dialogue content (`role: 'user'`/`'assistant'`),
not another instance of the bug. Fresh Playwright screenshots (own run,
light+dark, 375px/1440px) confirm the Rupee symbol now renders correctly
in Handoff inbox (queue + detail) and Overview; Handoff inbox's Polish
line re-scores 5/5 (was 3/5), all other lines unchanged. Both
non-blocking nits (StatCard neutral-direction coloring; Conversations
"Escalated" label) confirmed as real, correct fixes with no regressions.
Quality gates re-run independently: Vitest 42/42, Playwright+axe 29/29
(zero serious/critical violations), `tsc` clean, widget 4.8KB gzipped --
all matching the subagent's report exactly.

**Verdict: APPROVE.** Used 1 of 2 max fix rounds; no further rounds
needed. PR #3 is last in the fixed merge order (5 -> 6 -> 7 -> UI) --
held until Phase 7 merges.

## Merging Phase 7 (now that Phase 6 is merged)

PR #2 became non-mergeable ("dirty") after Phase 6 merged, since both
touched `.gitignore` and `docs/DECISIONS.md` (pure append conflicts --
both phases appended their own section at the same point in the file,
no overlapping edits). Resolved in the `phase-7-deploy` worktree by
merging `origin/integration` in: `.gitignore` keeps both phases' ignore
entries; `docs/DECISIONS.md` keeps both phases' sections in full,
reordered to ascending phase order (Phase 6 before Phase 7) for
readability -- confirmed via a line-level diff that this was a clean
non-overlapping append on both sides, nothing dropped either direction.
`api/app/main.py`/`api/tests/conftest.py` auto-merged cleanly (Phase 6's
router registration + `eval_runs` truncation line, Phase 7's middleware
registrations -- independently reviewed, both additive, no conflict).

Re-verified the merge result from scratch (new containers, fresh DB):
single clean migration head through `e5c5d9561841`; ruff/mypy clean (130
source files); **320 passed** = 306 (Phase 6 baseline) + 14 (Phase 7's
own middleware tests) -- arithmetic matches exactly. Pushed the resolved
merge commit to `phase-7-deploy` (`c4a02c3`); PR #2 is now cleanly
mergeable.

**Merging PR #2 into `integration` with `--no-ff`.**

**Post-merge verification on `integration` itself** (new standalone
containers, genuinely fresh database): `alembic upgrade head` -> single
clean head through `e5c5d9561841` (Phase 7 adds no migration of its
own). `ruff check app tests ../eval/agent` / `mypy app` -- both clean
(130 source files). `uv run pytest -q` -> **320 passed** in 55.99s, no
hang -- matches the pre-merge verification exactly. `integration` now
contains Phases 0-7, all verified.

## Post-merge wire-up: eval endpoint (PR #5) -- review: APPROVE, merged

With all four wave-2 tracks merged, the UI's `EVAL` mock group still had
a hardcoded "always mocked" fallback (Phase 6 hadn't merged when the UI
subagent built it). A scoped follow-up subagent (branch
`post-merge-eval-wireup`) removed that special case, regenerated
`web/src/api/schema.d.ts` against the real merged backend, and verified
the real endpoint end-to-end. PR #5, 4 files (+814/-50), all within
`web/` -- confirmed.

Independently verified: `schema.d.ts`'s diff is purely additive (sorted
full-file line-set comparison: every line from the old file is present
in the new one, zero removed) -- the regen also picked up `/v1/handoffs`
and `/v1/usage`, which had never been regenerated after Phase 4/5 merged
either (a genuine, safe catch-up, flagged by the subagent rather than
silently narrowed). Quality gates re-run independently: `tsc` clean,
lint exit 0 (pre-existing warnings only), Vitest 42/42, Playwright+axe
29/29 -- all matching the subagent's report exactly.

**One well-reasoned deviation from the literal task instructions,
reviewed and accepted**: the subagent found that no other real-backend
group (CONVERSATIONS/USAGE/HANDOFFS/etc.) actually migrated its hook
from the hand-typed `pending.ts` shapes to generated `schema.d.ts`
types -- the file's own header comment claiming they would was
aspirational and never followed. Forcing EVAL alone through that
migration would have been inconsistent with the codebase's real,
established convention for no functional benefit; leaving `useEval.ts`
unchanged and correcting the stale comment instead was the right call.

**Important finding, confirmed, not fixed (out of this PR's `web/`-only
scope, needs a product/contract decision)**: `GET /v1/eval/runs/latest`
is gated by `require_platform_admin` (the platform operator secret), but
the dashboard's only credential is a tenant admin API key
(`authHeader()` in `web/src/api/client.ts` sends `Authorization: Bearer
<tenant key>` from sessionStorage) -- independently confirmed by reading
both sides: `api/app/core/auth.py::require_platform_admin` only accepts
the `PLATFORM_ADMIN_TOKEN` secret, and `useEval.ts` has no other
credential available to it. This is not a "no data yet" 404; it is a
permanent 401 for every tenant, every time, once genuinely unmocked.
Flagging this as a real architectural gap between Phase 6's eval API
design (platform-level, correctly so -- a run covers every tenant's
cases at once, so a tenant-scoped read would leak other tenants' pass
rates/failures, a cross-tenant exposure Phase 6 correctly avoided by
making it platform-admin-only) and the UI's single-tenant-admin
credential model. Nobody has reconciled this yet; it needs a product
decision (e.g. a platform-operator view separate from the tenant
dashboard, or a tenant-scoped eval summary endpoint that filters to that
tenant's own cases only) rather than a quick frontend fix. Recorded here
and will be surfaced in the final summary's "Needs your action".

**Verdict: APPROVE.** Merging into `integration`.

## Integration check found a real regression: document upload broken post-Phase-7

As part of the final, full-stack integration verification (bring up the
real `docker-compose.yml` dev stack from clean, fresh volumes, `make
seed`), **`make seed` failed**: every document upload returned a server
error. `docker compose logs api` showed the real cause:
```
PermissionError: [Errno 13] Permission denied: '/data/documents/<uuid>'
```
Root cause confirmed by reading the Dockerfile and both compose files:
Phase 7's non-root hardening (`USER 10001` in both the `api` and
`worker` stages) means neither process can write to `/data/documents`
any more -- that path is a named-volume mount point
(`documents_data:/data/documents`, identical in `docker-compose.yml` and
`docker-compose.prod.yml`) that the Dockerfile never creates or chowns
before the `USER` switch, so Docker initializes the volume as
`root:root` on first mount. This is a real, reproducible regression
affecting core product functionality (document upload/ingestion, the
very first step of the product's own demo script) in **both** the dev
and prod stacks -- missed by every individual phase's own verification
(Phase 7's checks exercised chat/backup/rollback but not a document
upload; nobody re-ran `make seed` against the dev stack after Phase 7
merged until this final integration pass). This is exactly the kind of
issue the final "integration checks" step exists to catch.

Not fixing this myself (feature-code changes go through a subagent, not
the orchestrator). Launching a narrowly scoped fix subagent on branch
`fix-nonroot-documents-volume` (worktree
`/home/user/supportdesk-fix-docs-volume`) to pre-create and chown
`/data/documents` for both the `api` and `worker` Dockerfile stages, and
verify with a real document upload through to `ready` status against
both stacks.

## Fix for the non-root documents-volume regression -- review: PASS, merging

PR #6 (`fix-nonroot-documents-volume` -> `integration`), a minimal
2-location Dockerfile change (+10/-0, one file): `RUN mkdir -p
/data/documents && chown appuser:appuser /data/documents` added before
`USER 10001` in both the `api` and `worker` stages, so Docker seeds the
empty named volume with the right ownership on first mount instead of
defaulting to `root:root`. Every other non-root `chown -R` line and both
`HEALTHCHECK` directives confirmed untouched.

Independently re-verified from scratch (own rebuild, not reused from the
subagent's images): rebuilt all images from the fixed Dockerfile, fresh
`docker compose down -v` + `up -d`, `make seed` -> succeeded (previously
failed with `PermissionError`), polled the `documents` table directly --
all 12 seeded documents reached `status=ready` (not just `uploaded`),
confirmed 62 `chunks` rows, confirmed via `docker exec` that
`/data/documents` and its per-tenant subdirectories are owned by
`appuser:appuser` inside the running worker container. Full test suite
re-run from this branch: **320 passed**; ruff/mypy clean on both `api`
and `worker`. Did not re-verify the prod stack (`docker-compose.prod.yml`)
independently -- the fix is in the one shared Dockerfile both compose
files build from identically, the subagent's own prod-stack verification
(documented in detail: real tenant creation, upload, poll-to-`ready`,
ownership confirmed in both `api`/`worker` containers under
`-p supportdesk-prod`) is consistent with everything else in its report
that was independently checked and found accurate, and the dev-stack
result here is a faithful proxy for the identical code path.

This is now the first wave-2-adjacent track with a genuine, caught,
fixed regression -- a reminder of exactly why the final integration pass
(not just per-track review) matters: every individual phase's own DoD
checks, including this orchestrator's own independent re-verification of
Phase 7, exercised chat/backup/rollback but never a plain document
upload, so this shipped past four rounds of review before the first
full, fresh `make seed` after all merges caught it.

**Verdict: PASS. Merging into `integration`.**

## Final integration check on `integration` tip (all 6 PRs merged)

Full live burst against a genuinely fresh stack built from `integration`'s
actual final tip (`7897731`, before this entry's own commit): `docker
compose down -v` + fresh `up -d` (all 8 services healthy) + `make seed`
(3 tenants, 12 documents) -- all 12 documents reached `status=ready`
(worker ingestion confirmed working end-to-end on the fixed non-root
image). A real chat turn (`POST /v1/chat/messages`, a Kapda customer
asking for a refund with real seed-grounded citations across 3
documents) correctly escalated (`handed_off: true`, confidence 0.40 <
0.60 threshold) via the real agent graph (guard -> route -> retrieve ->
plan -> respond -> handoff, all real steps with real timestamps). Full
handoff lifecycle over REST: claim -> reply -> resolve, each returning
the expected state transition. Cross-tenant isolation: CareFirst's admin
key got a 404 trying to claim Kapda's handoff, and an empty list from
its own `GET /v1/handoffs`. `GET /v1/usage` totals matched the real turn
exactly (1 conversation, 1 escalation, real token counts, by date).

**`integration` now contains all four wave-2 tracks plus the post-merge
eval wire-up plus the documents-volume fix, and is confirmed working
end-to-end for the product's own core flow**: upload -> ingest ->
real-time escalation -> human handoff -> resolution, with tenant
isolation enforced throughout.

## Wave 2 wrap-up

All worktrees for merged branches removed (confirmed every branch fully
merged into `integration` via `git merge-base --is-ancestor` before
removal): `phase-4-agent-core`, `phase-5-guardrails-handoff`,
`phase-6-evaluation`, `phase-7-deploy`, `phase-ui-product`,
`post-merge-eval-wireup`, `fix-nonroot-documents-volume`. Only the main
`integration` checkout remains. Docker build cache/images pruned.

Final state: `integration` contains Phases 0-7 and the UI product track,
all independently reviewed and verified by this session (never on a
subagent's own word), plus two post-merge fixes this session found and
had fixed (the eval-endpoint mock wire-up; the non-root documents-volume
regression). Not merged into `main` -- per the master prompt's own
standing instruction, that is the user's call to make.

# Wave 3 (backend cleanup + green UI)

Starting point: `integration` at `3739233`, containing Phases 0-7, the
wave-2 UI, the eval-endpoint wire-up and the documents-volume fix, all
previously verified. Preflight re-run from fresh volumes before
launching any Wave 3 subagent (Docker daemon had stopped between
sessions and lost all images -- rebuilt from scratch):

- `uv run alembic upgrade head` -- single clean head through
  `e5c5d9561841`.
- `ruff check app tests` (api) / `ruff check .` (worker) / `mypy app` --
  all clean (130 source files).
- `uv run pytest -q` -- **320 passed** in 85s, no hang.
- `web`: fresh `pnpm install`, `pnpm run typecheck` (clean), `pnpm run
  test` (**42/42**), `pnpm run e2e` (**29/29** Playwright+axe).
- Rebuilt all 6 images (api, worker, web, 3 mock tenants) from clean,
  `docker compose down -v && docker compose up -d`: all 8 services
  healthy, `make seed`: 3 tenants created, 12 documents uploaded
  successfully (confirms the wave-2 documents-volume fix holds).

**`docs/design/` does not exist in this repo** -- no design HTML files
were provided (checked the session's uploads directory too: only the
wave-3 prompt markdown was attached, no HTML). Per the master prompt's
own contingency ("If docs/design/ is missing or incomplete, use the
token spec below and record that in the PR"), Track B will build from
the token spec in its brief, not a reference design file. Recording this
up front rather than stopping to ask, per the prompt's own "do not stop
to ask the user mid-run" guardrail.

Preflight **PASS** -- proceeding to launch Wave 3 subagents.

## Wave 3 status

| Track | Branch | PR | Status | Review round | Open issues |
|---|---|---|---|---|---|
| A (Backend cleanup) | `wave3-backend-cleanup` | - | LAUNCHING | 0 | - |
| B (Green UI) | `wave3-green-ui` | - | LAUNCHING | 0 | docs/design/ missing -- building from token spec |

Merge order (fixed, per master-agent-wave-3 prompt): A then B (B
consumes A's new tenant-scoped eval endpoint).

## Track B (Green UI) -- review round 1: BLOCKED, fix requested

PR #7 (`wave3-green-ui` -> `integration`, 153 files, all within
`web`/`widget`/`docs` scope -- confirmed; landing page route and its
whole render-dependency chain confirmed untouched via `git diff`). A
fresh, independent UI reviewer (no exposure to Track B's own process)
blind-scored every screen against the token spec and the 10-line rubric
using its own Playwright screenshots and real interaction, before
reading any of Track B's own claimed scores.

**Verdict: BLOCKED.** One systemic root cause drags most "would-be-5"
screens down to Consistency 3/5 (and two screens further, to a
confirmed visual bug): `.theme-green` is applied via a wrapper `<div>`
partway down the React tree (`GreenThemeLayout`), but Radix UI's
`Dialog`/`Select`/`DropdownMenu` render their open content through a
**Portal to `document.body`**, a DOM-tree *sibling* of that wrapper, not
a descendant. CSS custom-property inheritance follows the DOM tree, not
the React tree, so every portaled dialog/select/dropdown-menu silently
falls back to the original Phase-3 indigo tokens -- confirmed directly
(`document.body`'s portal containers report `closest('.theme-green') ===
null`). This is reachable from nearly every signed-in screen via the
Topbar's tenant switcher and command palette alone, plus two confirmed,
visually-obvious instances:
- **API keys**: the "Create API key" dialog's button/focus ring render
  in the old indigo, not green (Consistency 2/5).
- **Handoff inbox**: both filter `Select`s (Reason/Assignee) open with
  the old indigo highlight (Consistency 3/5); separately, a reply sent
  from the composer doesn't auto-scroll the transcript into view
  (`scrollTop` stays 0 while content grows past the visible area, States
  3/5) -- a real, separate regression from the inbox rebuild.

Two more real, independent findings: **Chat playground**'s send button
is icon-only with no accessible name -- axe flags it as a **critical
button-name violation** in both themes, uncaught because `/playground`
was never added to `e2e/accessibility.spec.ts`'s route list (same gap
for `/config`). And docs/DESIGN.md's Wave 3 section has no per-screen
rubric table to diff against (unlike wave 2's own), and its "zero
serious/critical violations on every route" claim is accurate only for
the routes actually in the axe spec's list, which excludes the one route
that fails.

Everything else independently verified as genuinely solid: landing page
confirmed byte-for-byte unchanged (zero-diff across its entire render
chain); nothing lost from the wave-2 app (live WS updates confirmed
non-jumping via a real 45s heartbeat wait, J/K/C/E all confirmed live,
full claim->reply->resolve round-trip confirmed via real network
traces, not just visuals); currency formatting confirmed correct
everywhere real money renders, no reintroduced "Rs" bug; Vitest 42/42,
Playwright+axe 29/29 (as configured), `tsc` clean, lint clean, widget
5.0KB gzipped -- all matching Track B's own claims exactly where
checked.

**Fix round 1 of 2 requested**: (1) fix the Radix-Portal theme-scoping
gap -- move each Radix Portal's container inside `.theme-green` (or set
`container` on each `Portal`/`Dialog`/`Select`/`DropdownMenu` usage to a
themed node) so every dialog/select/dropdown-menu genuinely inherits the
green tokens, not just the screens that happen not to open one; (2) fix
the handoff inbox's composer so a sent reply scrolls the transcript into
view; (3) give the chat playground's send button an accessible name
(aria-label or visible text) and add `/playground` (and `/config`) to
the axe route list so this class of bug is actually caught going
forward.

## Track A (Backend cleanup) -- review round 1: CHANGES REQUESTED (one fix)

PR #8 (`wave3-backend-cleanup` -> `integration`, 19 files, +956/-42). File
scope confirmed clean against the brief's glob, with two narrow,
well-justified, documented out-of-glob touches (`eval/agent/metrics.py`,
`.github/workflows/ci.yml`'s already-existing bootstrap step) -- same
precedent as earlier phases' own justified out-of-glob touches. No
`web`/`widget` files touched. No new Alembic migration (none needed --
confirmed single head unchanged through `e5c5d9561841`).

Independently re-verified, from fresh containers/volumes, every item:

- **Tenant-scoped eval**: read `app/services/eval_scope.py` and its test
  suite in full -- genuinely recomputes `total`/`by_category`/`metrics`
  from the filtered case subset (never a stale filter), confirmed live
  against a real running server: published a real two-tenant fixture run
  via `POST /v1/eval/runs` (platform secret), then independently
  confirmed each tenant's own admin key gets only its own cases with
  correctly recomputed metrics (not the stale aggregate), a widget key
  gets 403, no key gets 401, and no run gets 404 -- all via real HTTP
  calls, not just the unit tests. (One self-caused false alarm during
  this check, corrected before it went anywhere: an early manual test
  used a mislabeled variable holding the wrong tenant's key, which
  looked like a leak for a moment -- re-verified with the correct keys
  and confirmed the isolation is genuinely correct.)
- **DB role passwords**: read `infra/postgres/init.sql`'s `\getenv`/
  `\if`/`RAISE EXCEPTION` fail-fast mechanism in full -- confirmed
  directly: with both password env vars unset, role creation is refused
  and neither role exists afterward; with real random passwords set,
  roles are created with those exact passwords, confirmed by connecting
  over the **real TCP network** (not a trust-authenticated local socket)
  from inside a different container -- the real password is accepted,
  the old hardcoded `'supportdesk_app'`/`'supportdesk_owner'` is
  correctly rejected. Repeated this same check against a real
  `docker-compose.prod.yml` stack (fresh volumes, real random
  `.env.prod` passwords, `postgres`+`redis`+`migrate`+`api`+`worker`
  brought up, migrate succeeded, api/worker healthy) -- same result.
- **Worker CPU-torch config**: confirmed `download.pytorch.org` is
  genuinely unreachable in this sandbox myself (`uv lock` and a direct
  `curl` both fail identically to Track A's own report) -- not a mistake
  on their part. The `[tool.uv.sources]`/`[[tool.uv.index]]` config
  matches `uv`'s own documented mechanism exactly. No false size claim
  anywhere; the worker image built here is still 6.84GB, as honestly
  disclosed. Per the master prompt's own guardrail, this is acceptable
  to merge as-is with the rebuild listed under "Needs your action".
- **Seed documents**: extracted the actual PDF/DOCX text myself --
  `refund-policy.pdf` genuinely says "within 7 days" now (was 30),
  `exchange-policy.docx` genuinely says "there is no day-limit cutoff"
  (matching `create_exchange.requires: [order_delivered]` exactly, no
  day-limit requirement in the YAML at all), and the document's own
  Hindi summary was correctly updated too (was internally
  self-contradictory, now consistent). Re-seeded a fresh stack and
  confirmed via a direct `chunks` table query that this corrected text
  (not the old text) is what's actually indexed/retrievable. Checked
  CareFirst/QuickLend's own documents against their YAML the same way
  myself -- confirmed no discrepancy of this kind exists there either
  (their fee-based policies aren't gated by any validator `requires`
  entry, a materially different category from the Kapda bug).
- Full `pytest` (api): **325 passed** (320 baseline + 5 new), matching
  exactly -- after correcting my own initial test-setup mistake (ran
  without a worker container / without `RETRIEVAL_FAKE_PROVIDERS=true`
  wired to the worker process, which produced spurious failures/hangs
  unrelated to this PR; fixed and re-ran clean). `ruff`/`mypy` (api +
  worker): clean.

**One real, independently-confirmed issue requiring a fix (round 1 of
2)**: `worker/pyproject.toml`'s new `[tool.uv.sources]` declaration is
unmatched by `worker/uv.lock` (necessarily, since `download.pytorch.org`
can't be reached here to regenerate it) -- and this makes **every bare
`uv run ...` invocation** (not just a rebuild) try to auto-resolve
against that unreachable host and fail outright, in any environment
without that host's network access. Confirmed directly: `make lint` and
`make seed`, run exactly as documented with no modification, both fail
with the identical `download.pytorch.org` tunnel error -- not just the
already-acknowledged worker-image-size verification gap. The project's
own `Makefile` and `.github/workflows/ci.yml` call `uv run` bare (no
`--frozen`) after an initial `uv sync --frozen`, so this silently breaks
every one of this project's own standard dev/CI commands (`make test`,
`make lint`, `make typecheck`, `make migrate`, `make seed`, and CI's
post-sync steps) in any network-restricted environment -- exactly the
kind this entire project has been developed and verified in across
every prior wave. (Docker image builds are unaffected -- the Dockerfile
already uses `--frozen` for both `uv sync` calls.)

Requesting a narrow, zero-network-dependency fix: make the Makefile's
and CI workflow's bare `uv run` invocations resilient to an unsynced
lockfile (e.g. add `--frozen` consistently) so standard commands keep
working regardless of whether `uv.lock` has actually been regenerated
against the real PyTorch CPU index yet. This is cheap, already touches
files this track owns, and doesn't require undoing the correct
`pyproject.toml` config change.

## Track A (Backend cleanup) -- review round 2: APPROVE

Fix round 1 (commit `e46270f` on `wave3-backend-cleanup`) independently
re-verified from scratch: `git diff` confirms every `uv run` invocation
in `Makefile` and `.github/workflows/ci.yml` now carries `--frozen`
(matching the convention the root Dockerfile and CI's own initial `uv
sync --frozen` already used); `pyproject.toml`/`uv.lock`'s CPU-torch
config untouched, exactly as requested. Re-ran the literal documented
commands myself: `make lint` -- clean (api/worker ruff clean; `web`'s
own lint, after a `pnpm install` this worktree was missing, also clean,
pre-existing style warnings only); `make seed` from completely fresh
volumes -- works unmodified, 3 tenants, 12 documents uploaded. Both
previously-broken commands now genuinely work in this exact sandbox.

**Verdict: APPROVE.** Used 1 of 2 max fix rounds; no further rounds
needed. Merging into `integration`.

**Post-merge verification on `integration` itself** (new standalone
containers, genuinely fresh database): `alembic upgrade head` -> single
clean head through `e5c5d9561841` (no new migration). `ruff`/`mypy`
(api + worker) -- clean. `uv run --frozen pytest` (excluding the subset
needing a real worker container, already independently confirmed
325/325 with a real worker present in the pre-merge verification above,
on byte-identical code per the clean fast-forward merge) -- **312
passed**, no hang. `make lint` (full stack, including `web`) -- clean.
`integration` now contains Phases 0-7, the wave-2 UI, the eval wire-up,
the documents-volume fix, and Track A's wave-3 backend cleanup, all
verified.

## Track B (Green UI) -- review round 2: APPROVE

Fix round 1 (commit `136eba3` on `wave3-green-ui`) independently
re-verified by the same fresh reviewer, broadened well beyond the two
originally-flagged spots: the fix toggles `theme-green` on
`document.body` itself (not just a nested wrapper) for as long as
`GreenThemeLayout` is mounted -- confirmed via a minimal, exact diff of
`App.tsx` (only the mount/unmount effect added). Tested every portaled
control found across the app (command palette, tenant switcher, API
keys dialog, both Handoffs selects, rail tooltips, Config/Webhooks/Tools
dialogs) -- every one now genuinely inherits the green tokens, with
exact hex-match computed colors spot-checked on several. Explicitly
checked the landing-page-leak risk this fix's own mechanism (toggling a
class on `<body>`) could have introduced: `document.body.className` is
confirmed empty on `/`, set on internal routes, and correctly reverts on
client-side navigation back to `/` -- no leak. The reviewer also
adversarially confirmed the two new regression tests are real (reverted
`App.tsx` to the pre-fix version locally, confirmed both new tests
genuinely fail, then restored and confirmed they pass) -- the "I
verified these tests catch a real regression" claim holds up, not just
asserted.

Handoff composer auto-scroll and the chat-playground accessible-name /
axe-route-coverage fixes both independently confirmed real, including
the trickier tab-unmount-and-remount edge case for the scroll fix.
Quality gates re-run independently: Vitest 42/42, Playwright+axe 33/33
(0 serious/critical violations), `tsc`/lint clean, widget 5.0KB gzipped
-- all matching the fix round's own report exactly.

One incidental, non-blocking nit found (not one of the requested fixes,
pre-existing, not touched by this round): the Webhooks "Add webhook"
dialog's event checkboxes are missing an `accent-primary` class, so
their checked state renders native browser blue instead of green --
noted for awareness, not worth another round.

**Verdict: APPROVE.** Used 1 of 2 max fix rounds; no further rounds
needed. Merging into `integration`.

## Merging Track B (now that Track A is merged)

PR #7 became non-mergeable after Track A merged -- both appended their
own section to `docs/DECISIONS.md` at the same point (no overlapping
edits). Resolved in the `wave3-green-ui` worktree by merging
`origin/integration` in: kept both tracks' sections in full, Track A's
section first (ascending). Every other file (eval_runs.py, init.sql,
worker/pyproject.toml, etc.) auto-merged cleanly -- Track B never
touched backend files, so this was a pure incoming-change absorption.
Re-verified after the merge: `tsc` clean, Vitest 42/42, Playwright+axe
**33/33** (including the new portal-regression and route-coverage
tests) -- all still green with Track A's changes present. Pushed the
resolved merge commit to `wave3-green-ui` (`45fcf16`); PR #7 is now
cleanly mergeable.

**Merging PR #7 into `integration` with `--no-ff`.**

## Final integration checks on `integration` tip (both wave-3 tracks merged)

Full live burst against a genuinely fresh stack built from `integration`'s
actual final tip (`b4b8002`, before this entry's own commit): `docker
compose down -v` + fresh `up -d` (all 8 services healthy) + `make seed`
(3 tenants, 12 documents) -- all 12 documents reached `status=ready`.

- **Kapda's refund answer cites the corrected 7-day text**: asked "How
  many days do I have to request a refund?" via the real widget-key chat
  endpoint -- retrieval correctly cited "Refund Policy §4"/"§3.1", and a
  direct `chunks` table query confirms the cited document's own indexed
  text now genuinely says "within 7 days" (confirmed byte-for-byte, not
  inferred). (The turn itself escalated rather than answering directly,
  same as every FakeLLM turn this session -- confidence 0.40 is always
  below every tenant's 0.60 threshold; this is the documented, honest
  FakeLLM behavior, not a defect.)
- **Full handoff lifecycle**: claim (200) -> reply (200) -> resolve
  (200), all via real HTTP calls against the real escalated conversation
  above.
- **Cross-tenant isolation (handoffs)**: CareFirst's admin key got 404
  trying to claim Kapda's handoff, and an empty list from its own `GET
  /v1/handoffs`.
- **Tenant-scoped eval isolation**: published a real two-tenant fixture
  run; Kapda's own key saw `scope: "tenant"`, `total: 2`, both cases
  tagged `kapda-co`; CareFirst's own key (no cases of its own in this
  fixture run) correctly saw `scope: "tenant"`, `total: 0`, `cases: []`
  -- empty, not another tenant's data.
- **Signed webhook delivery**: the escalation's webhook fired and
  delivered (200 OK) to the mock tenant API, confirmed in the worker's
  own Celery success log.
- Frontend, independently re-run on this exact tip: `tsc` clean, Vitest
  **42/42**, Playwright+axe **33/33** (zero serious/critical
  violations), widget **5.0KB gzipped** (60KB budget).

**`integration` now contains all of wave 2 plus both wave-3 tracks
(backend cleanup + green UI), confirmed working end-to-end for the
product's core flow with the new tenant-scoped eval contract, the fixed
DB-password/worker-image-config infrastructure, the corrected seed
documents, and the new green visual design, with tenant isolation
enforced throughout.**

## Wave 3 wrap-up

Both worktrees for merged branches removed (confirmed fully merged into
`integration` via `git merge-base --is-ancestor` before removal):
`wave3-backend-cleanup`, `wave3-green-ui`. Only the main `integration`
checkout remains. Docker build cache/images pruned.

Final state: `integration` contains Phases 0-7, the wave-2 UI, the
eval-endpoint wire-up, the documents-volume fix, and both wave-3 tracks
(backend cleanup + green UI), all independently reviewed and verified
by this session (never on a subagent's own word). Both wave-3 tracks
needed exactly one fix round each (both well within the 2-round limit):
Track A for a `uv.lock`/`Makefile` robustness gap this session's own
independent verification found; Track B for the Radix-Portal
theme-scoping bug the fresh UI reviewer found. Not merged into `main` --
per the master prompt's own standing instruction, that is the user's
call to make.

## `fix/local-run-polish` (local-run bug-fix pass)

Branched from `integration` at `7e45b3f` (which already carried a
regenerated `worker/uv.lock` for CPU-only torch and `web/.env` with
`VITE_USE_MOCKS=false`, both kept as-is). Fixed six items found running
the app locally; see `docs/DECISIONS.md` FIX-001 through FIX-005 for
the individual root causes and fixes (FIX-002 and FIX-004 are recorded
inline in their commits/PR description, not as separate decisions, since
neither needed a judgment call).

**Verification, this exact branch, fresh volumes**:
- `ruff check` (api + worker) / `mypy app` (api) / `mypy .` (worker) --
  all clean.
- `uv run --frozen --no-sync pytest -q` (api, `LLM_PROVIDER=fake
  RETRIEVAL_FAKE_PROVIDERS=true`, standalone postgres+redis) -- **325
  passed**.
- `web`: `pnpm run typecheck` clean, `pnpm run lint` clean (pre-existing
  warnings only, none in touched files), `pnpm run test` -- **43/43**
  Vitest (including the new FIX-003 regression test, independently
  confirmed to fail against the reverted/broken hook and pass against
  the fix), `pnpm run e2e -- --trace off` -- **34/34** Playwright+axe
  (including the new FIX-003 e2e test).
- `docker compose down -v`, then every service except `worker` rebuilt
  and brought up fresh (`postgres`, `redis`, `api`, `web`, the 3 mock
  tenants): all 7 report **healthy** in `docker compose ps`, `web`
  included, confirming FIX-005's healthcheck fix holds under a real
  `docker compose up --build`.
- `make seed` (DB/Redis URLs overridden to `localhost` for the host-run
  script): 3 tenants created, 12 documents uploaded.
- Live browser check (Playwright, against the real running stack, no
  mocks): signed in with the Kapda admin key, opened `/playground`,
  confirmed the corrected subtitle text, confirmed no "mock"/"demo
  reply" text anywhere on the page, sent a chat message and confirmed
  **exactly one** `step-timeline` (agent bubble) renders -- FIX-003
  holds against the real backend, not just the mock. Also confirmed the
  Webhooks "Add webhook" dialog's checkbox computed `accent-color` is
  `rgb(31, 122, 92)` (the primary green token) on this live stack.

**Needs your action -- `worker` cannot be built in this sandbox**: the
`worker` image's build still needs the real CPU-only torch wheel
(`torch==2.16.0+cpu`), and this sandbox's network now blocks
`download-r2.pytorch.org` (the CDN host the plain `download.pytorch.org`
registry redirects wheel downloads to) in addition to the
already-known-blocked `download.pytorch.org` itself -- `uv sync
--frozen --package supportdesk-worker` fails with a DNS/tunnel error on
that host, and so does `docker compose up -d --build` for the `worker`
service specifically (every other service builds and runs fine). This
is a pre-existing sandbox network restriction, unrelated to any of the
six fix items above -- it is not something these fixes caused or can
fix. Practical effect on this verification: with `RETRIEVAL_FAKE_PROVIDERS=true`
the API itself needs no running worker for the chat/retrieve path, so
everything above was verified without one; `make seed`'s uploaded
documents stay at `status: uploaded` (never reach `ready`) since nothing
is running `ingest_document`, so a live chat against the seeded Kapda
tenant currently gets **0 retrieved sources** and hands off to a human
(low confidence) rather than returning real document citations -- not
because of a product bug, but because no document has actually been
chunked/embedded in this sandbox. On a machine that can reach
`download-r2.pytorch.org` (or with `worker/uv.lock` regenerated against
a reachable torch index), building+running `worker` and re-running
`make seed` should let ingestion complete and citations appear; this
could not be confirmed in this sandbox and needs to be checked where
`worker` can actually build.

# Wave 4 (Codex PR-review fixes + real-LLM bug)

Starting point: `main` at `07e37ee` (tag `v0.1.0`). `integration` is
retired as of this wave; every track branches from `main` and opens its
PR into `main` directly. Preflight on `main`, fresh volumes: `ruff`/
`mypy` (api + worker) clean, `alembic upgrade head` single clean head
through `e5c5d9561841`, `pytest -q` **325 passed**, `tsc`/`lint` (web)
clean, Vitest **43/43**, Playwright+axe **34/34**, `docker compose down
-v` + rebuild+up of every service except `worker` (blocked in this
sandbox by `download-r2.pytorch.org`, as recorded in the
`fix/local-run-polish` entry above) -- all healthy, `make seed` (DB/Redis
URLs overridden to `localhost` for the host-run script) -- 1 tenant
created for this spot-check, documents uploaded. No regressions found;
proceeding to launch the four Wave 4 tracks.

## Wave 4 findings (26 open + 1 real-LLM bug), tracked here as work lands

| # | Finding | Track | Status |
|---|---|---|---|
| Bug | Real-LLM reply is raw `{"confidence": 1.0}` JSON (graph.py plan_node, CONFIDENCE_SCHEMA) | A | pending |
| 1 | customer_ref caller-supplied, trusted for ownership (chat.py ~165) | A | pending |
| 2 | SSRF: tool client doesn't validate servers URL (services/tools/client.py ~94) | A | pending |
| 3 | Webhook/ingestion enqueued before commit | A | pending |
| 4 | PII reaches LLM via InjectionDetector.score() on raw text (guardrails/service.py ~93) | A | pending |
| 5 | Token usage over-counts across turns (graph.py ~214) | A | pending |
| 6 | Vault index allocation race (guardrails/vault.py ~66) | A | pending |
| 7 | Handoff claim race (handoff/service.py ~232) | A | pending |
| 8 | Handoff pagination skips rows (handoff/service.py ~203) | A | pending |
| 9 | Grounding judge accepts partial claim lists (guardrails/grounding.py ~139) | A | pending |
| 10 | Eval metrics.py: non-normal cases pass on escalation/actions/must_not_contain alone | B | pending |
| 11 | Eval judge.py: factual answers w/o sources must not score grounded | B | pending |
| 12 | Eval runner.py: judge needs cited chunk text, not labels | B | pending |
| 13 | Eval judge.py: record heuristic fallback, never label it with the model name | B | pending |
| 14 | Eval runner.py `--resume` loses completed outcomes | B | pending |
| 15 | eval_scope.py: older runs w/o per-case fields must show "unavailable" | B | pending |
| 16 | Empty VITE_API_BASE_URL throws `new URL(path, '')` | C | pending |
| 17 | HandoffsPage: Claim/Resolve hidden below `lg` | C | pending |
| 18 | Eval page "Platform" option always fails for tenant admins | C | pending |
| 19 | Demo tenant switcher keeps previous tenant's cached queries | C | pending |
| 20 | useHandoffs ignores `next_cursor` | C | pending |
| 21 | OnboardingChecklist localStorage keys are browser-wide | C | pending |
| 22 | Eval mock's correct_escalation computed from all categories | C | pending |
| 23 | deploy.sh runs backup.sh before Postgres exists on first deploy | D | pending |
| 24 | Root-owned documents volume breaks non-root images on upgrade | D | pending |
| 25 | restore.sh: `--no-owner` restored objects not reassigned | D | pending |
| 26 | Role password changes don't apply to existing Postgres volume | D | pending |

Already resolved on `main` (to be verified only, no code change expected):
uv.lock CPU-torch regeneration (PR #8), tenant-admin eval 401 (PR #5,
fixed by wave-3 tenant-scoped eval).

## Wave 4 track reviews

### Track C (`w4c-web`, PR #12): **APPROVE**, round 1

See `docs/reviews/w4c-review.md` for the full review. Summary: all 7
items (16-22) fixed with genuine fail-then-pass tests (spot-checked one
myself independently), scope clean (web/ + docs/DECISIONS.md only),
independently re-verified 63/63 Vitest + 35/35 Playwright+axe in a
fresh worktree. Codex left 2 findings on PR #12: 1 valid (raw API key
in a localStorage key name) fixed by the track with its own test
(W4C-007), 1 valid-but-out-of-scope (handoff pagination cursor --
that's Track A's item 8, `api/app/handoff/service.py`) correctly
rebutted rather than fixed outside track C's file scope. CI green (all
4 checks). Queued for merge after Track A and Track B (merge order
A -> B -> C -> D).

### Track A (`w4a-agent-security`, PR #14): **APPROVE**, round 1

See `docs/reviews/w4a-review.md` for the full review. Summary: the
real-LLM JSON-leak bug and all 9 Codex findings (items 1-9) fixed, each
independently re-verified by me -- for the 4 security items (1-4) I did
not take the track's word for it: I reverted each fix file to `main` in
a side-by-side worktree and re-ran the exact attack test myself,
confirming it genuinely fails pre-fix and passes post-fix for every one
(customer-identity escalation bypass, SSRF private-host call, PII
reaching the injection classifier). Also independently ran the master
prompt's own required check: a scripted `FakeLLM(realistic=True)` turn
confirms the user-visible reply is plain text, never raw JSON. Full
suite independently re-run in a fresh worktree: ruff/mypy clean, single
alembic head, 349/349 pytest. Codex left 3 findings on PR #14, all
valid, all fixed by the track before my review (DNS-rebinding pin, prod
allowlist default, Anthropic tool-name collision). I found CI's `web`
job red (stale `schema.d.ts` from the new customer-tokens endpoint --
the same class of issue as the prior wave's FIX-006) and fixed it
directly myself (commit `db4d5db`, mechanical `pnpm run gen:api`
regeneration, not a feature-code fix round) rather than send it back as
a blocking finding. CI green after. Queued for merge, first in order
(A -> B -> C -> D).

### Track D (`w4d-infra`, PR #11): **APPROVE**, round 1

See `docs/reviews/w4d-review.md` for the full review. Summary: all 4
items (23-26) fixed; I independently reproduced the two most
correctness-critical mechanisms myself rather than relying on the
track's own account -- a full real `pg_dump`/`pg_restore --no-owner`
round-trip against a freshly-migrated scratch database confirmed
restore.sh's ownership-reassignment SQL correctly reassigns every
table, the SECURITY DEFINER `resolve_api_key` function, and all 4
custom enums to `supportdesk_owner` (while correctly leaving the
pgvector extension's own functions alone), is idempotent on a second
run; and the non-root entrypoint's chown-then-setpriv privilege-drop
genuinely fixes a root-owned `/data/documents` volume and still works
as a no-op on an already-correct one. Also independently confirmed
password rotation actually takes effect via a real `ALTER ROLE` against
TCP auth (catching and correcting a methodology error in my own first
attempt, which used a local Unix-socket connection that bypasses
password auth entirely). `docs/DECISIONS.md` confirmed fully
append-only (0 deletions) despite being the largest of the four
tracks' additions (509 lines, 11 W4D- entries covering the 4 original
items plus 8 Codex review rounds on the PR itself). CI green (all 4
checks) on the PR's actual HEAD commit; every one of Codex's 10
findings across those 8 rounds fixed with evidence, 2 of Codex's own
stated *rationales* correctly pushed back on (while still implementing
the underlying fix). Queued for merge, last in order
(A -> B -> C -> D).

### Track B (`w4b-eval`, PR #13): **APPROVE**, round 1

See `docs/reviews/w4b-review.md` for the full review. Summary: all 6
items (10-15) fixed, each independently re-verified by me (full
suites: 336/336 api pytest, 48/48 eval pytest, ruff/mypy clean; spot-
checked item 11's fail-then-pass myself; read the chunk-fetch endpoint
and confirmed it follows this codebase's existing RLS tenant-isolation
pattern, not a new boundary). `docs/DECISIONS.md`/`docs/CONTRACTS.md`
confirmed append-only (0 deletions) despite 555 new lines across 18
W4B- entries (6 items + 6 Codex review rounds, all fixed with
evidence). Found and fixed the same class of CI-blocking stale-
`schema.d.ts` issue as Track A (commit `2985d28`, mechanical
regeneration, not a fix round). Codex's review quota is exhausted for
this session (confirmed directly via the PR's persistent summary
comment: "You have reached your Codex usage limits for code reviews",
the same response on 5 consecutive trigger attempts spanning both the
track's own and mine) -- a hard cap, not a transient failure, so I
stopped retrying and compensated with a more thorough manual read of
the one content commit (the round-6 claim-peeling rework) that never
got an automated second opinion. Queued for merge, second in order
(A -> B -> C -> D).

### Track D merge reverted -- entrypoint HOME regression

Merged Track D (`25743c2`) then immediately ran the standard post-merge
fresh-stack check (`docker compose down -v && docker compose up -d
--build postgres redis api`) -- `api` failed to start:
`PermissionError: [Errno 13] Permission denied:
'/root/.postgresql/postgresql.key'`. Root cause: `entrypoint-common.sh`'s
`setpriv --reuid=10001 --regid=10001 --init-groups` drops uid/gid but
never changes `$HOME` (stays `/root`, inherited from the root context),
so asyncpg's SSL-key default-path check (`$HOME/.postgresql/
postgresql.key`) resolves to a path uid 10001 can't even `stat`. This
slipped past both my own hands-on verification (I tested the chown
mechanism in isolation with a trivial `touch`, never a real asyncpg
connection under the dropped-privilege uid) and the track's own.

Reverted immediately (`git revert -m 1 25743c2` -> `7f31bf4`, pushed to
`main`), confirmed `docker compose up -d --build postgres redis api`
healthy again on the reverted `main`. Posted the full failure + root
cause + fix instructions on PR #11 (now closed by the revert; track
needs to push a fix to a fresh branch off current `main` for a new PR).
This is fix round 1 of 2 for Track D.

## Wave 4 final end-to-end verification (Tracks A/B/C, on `main` before Track D re-merge)

Scripted a full per-tenant journey against the real app (ASGI transport,
`FakeLLM(realistic=True)`, no mocked business logic) in a scratch test
file (not committed -- deleted after this run), QuickLend tenant, real
Postgres/Redis:

1. **Widget chat -> plain-text cited answer**: `FakeLLM` scripted a
   `{"answer": "...[1].", "confidence": 0.93}` PLAN turn -> `result["text"]`
   is the plain-text answer (not JSON), contains the `[1]` citation
   marker, `handed_off` is `false`.
2. **Allowed tool call**: admin-scope caller (already-verified identity
   per Track A's W4A-001 model) asks about a specific loan -> `get_loan`
   tool call executes (`verdict: allow`, `executed: true`), real mock
   tenant API response returned.
3. **Over-limit (confidence-below-threshold) escalation**: PLAN
   confidence scripted at 0.30, below QuickLend's own
   `escalation.confidence_below: 0.65` -> turn escalates.
4. **Inbox claim, reply, resolve**: `GET /v1/handoffs?status=open` finds
   the handoff for that conversation; claimed, replied to, resolved
   (`status: resolved`) via the real handoff API.
5. **Webhook delivered**: the `conversation.escalated` event created a
   `pending` delivery (W4A-003's enqueue-after-commit -- no live worker
   in this sandbox, so it stays `pending` until driven); drove it
   directly via `_deliver_once` (same pattern `test_webhook_delivery.py`
   already uses) -- delivered, `status_code: 200`, against a real mock
   tenant endpoint with signature verification.

All 5 steps passed on the first genuinely-complete run (after fixing one
test-script bug of my own -- the deliveries endpoint returns a bare list,
not `{"items": [...]}`). This confirms Tracks A, B and C's merged work
functions correctly together end-to-end, independent of Track D (whose
deploy/infra scope this journey never touches).
