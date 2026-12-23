# Wave 4 Track D (`w4d-infra`, PR #11) review

**Verdict: APPROVE** (round 1 -- the 8 Codex review rounds the track
went through happened entirely before handing back to me; none of that
counts against my own 2-round limit, since it was the track's own
pre-report Codex loop, not a blocking finding I sent back).

## Scope check
Diff touches `Dockerfile`, `api/docker-entrypoint.sh`,
`worker/docker-entrypoint.sh` (new), `infra/docker/entrypoint-common.sh`
(new), `deploy/{deploy,backup,restore}.sh`, `docker-compose.prod.yml`,
`docs/DEPLOY.md`/`docs/RUNBOOK.md` (track-owned, not append-only
restricted), and `docs/DECISIONS.md` (confirmed **zero deletions** --
fully append-only compliant, despite being large: 509 new lines, 11
new W4D- entries documenting 4 original items + 7 PR review rounds).
No application feature code touched.

## Independent, hands-on verification (not just reading the diff)

I did not take the track's "verified against real containers" claims on
faith -- for the two most correctness-critical mechanisms, I built an
independent, from-scratch reproduction myself:

**Item 25 (restore.sh ownership reassignment) -- full round-trip,
independently reproduced:**
Stood up a scratch Postgres with the project's real `infra/postgres/
init.sql`, ran the real Alembic migrations against it (creating the
actual schema: `resolve_api_key` the SECURITY DEFINER function,
`handoff_status`/`action_verdict`/`conversation_status`/`document_status`
enums, every table), then did a genuine `pg_dump` -> `pg_restore
--no-owner` round-trip into a second database exactly as `restore.sh`
does. Confirmed ownership *before* running the fix's SQL: every table,
`resolve_api_key`, and all 4 enums were `postgres`-owned (the restoring
superuser), while the pgvector extension's own ~120 functions were also
nominally `postgres`-owned (extension-owned, via `pg_depend`). Extracted
and ran the exact reassignment SQL from `restore.sh` directly: afterward,
every table, `resolve_api_key`, and all 4 enums are correctly
`supportdesk_owner`-owned, while the pgvector extension's functions are
correctly left alone (untouched, as intended -- confirmed `vector_in`
stays `postgres`-owned). Re-ran the same SQL a second time: no errors,
no changes -- genuinely idempotent.

**Item 24 (non-root entrypoint ownership fixup) -- mechanism
independently reproduced:**
Full image build hit transient sandbox network flakiness unrelated to
this PR (an existing `en-core-web-sm` dependency download, nothing this
track touched) that I couldn't get past after several retries, so I
tested the actual logic directly against the same base image
(`python:3.12-slim`, confirmed `setpriv` is present out of the box, no
extra package needed) instead of through a full image build: created a
root-owned `/data/documents`, ran `entrypoint-common.sh`'s
`fix_documents_ownership_and_drop_privileges` as root -- it correctly
logged the ownership mismatch, chowned to 10001, re-exec'd via
`setpriv`, and a file write inside `/data/documents` then succeeded as
uid 10001. Ran it a second time against an already-correctly-owned
volume: no chown attempted (confirmed no log line), privileges still
correctly dropped. Both paths work as documented.

**Item 26 (password rotation) -- independently reproduced, including
catching my own first test's methodology error:**
Ran the exact `ALTER ROLE ... WITH PASSWORD` the fix issues against the
scratch Postgres. My first attempt (via `docker exec psql`, a local
Unix-socket connection) showed the *old* password still "working" after
rotation -- which would have been a real finding, except the local
socket's default `pg_hba.conf` trusts it regardless of any password at
all, so that test was testing the wrong thing. Retested over TCP (the
same connection path `api`/`worker` actually use) with `-h localhost`:
the old password then correctly fails with "password authentication
failed", and the new (rotated) password succeeds. The fix is genuinely
effective where it actually matters.

**Item 23 (first-deploy backup skip):** read `postgres_data_exists()` in
full -- correctly checks both the (possibly-stopped) container and the
project-scoped named volume, not just one or the other, with the
project-name scoping explained and justified in its own comment.
Consistent with the rest of the script's demonstrated care; not
re-run end-to-end myself given the other three items' direct
verification and this function's straightforward logic.

## Codex review on PR #11
20 comments total (10 findings + 10 replies), spanning 8 rounds. Every
finding was fixed with a new commit, a code comment citing the exact
evidence from testing it, and a reply with that evidence. The last two
(worker-fallback password capture, comparing app passwords too, not
just owner passwords) are exactly as the track's own report described;
I independently confirmed those replies exist and reference commit
`dbc0fc2` (the PR's actual HEAD). Two of Codex's *rationales* (round 3's
enum-types claim, round 4's aggregate claim) were corrected rather than
accepted at face value -- the track tested the specific failure Codex
described and found it didn't reproduce on this project's actual
Postgres 16 setup, said so plainly in both the reply and
`docs/DECISIONS.md`, but implemented the fix anyway since it's correct
and cheap regardless. I read this exchange and agree with the track's
read: a healthy amount of skepticism toward an automated reviewer's
stated *reasoning*, while still taking the underlying suggestion
seriously.

## One flagged-but-out-of-scope observation
The track noted `deploy_tag()`'s final `--no-deps` restart never
explicitly starts `redis`. Correctly left unfixed (outside items 23-26
and outside this PR's already-large footprint) and flagged for
awareness -- noting it here too so it isn't lost; low severity (redis
is a long-running service that would already be up from a previous
deploy or `docker compose up` in virtually every real scenario) and not
a blocker for this PR.

## Decision
APPROVE. Last in the merge order (A -> B -> C -> D).

## Fix round 1 (PR #15, replaces reverted PR #11)

**Verdict: APPROVE.**

My initial post-merge verification of the original PR #11 found a real
regression (not caught by either my own or the track's isolated
entrypoint test): `docker compose up -d --build postgres redis api` on
a fresh dev stack crashed `api` outright --
`PermissionError: [Errno 13] Permission denied: '/root/.postgresql/
postgresql.key'`. Root cause: `setpriv`'s privilege drop never updates
`$HOME`, which stays `/root`; asyncpg's SSL-key default-path probe
(`Path(f"{HOME}/.postgresql/postgresql.key").exists()`) raises
`PermissionError` (not swallowed, unlike `FileNotFoundError`) once uid
10001 can't even `stat` past root-owned, mode-700 `/root`.

Reverted the merge from `main` (`7f31bf4`), reported the exact failure,
traceback, root cause and required fix on PR #11, and sent it back to
the track for fix round 1.

**Fix**: `export HOME=/nonexistent` immediately before the `setpriv`
re-exec in `entrypoint-common.sh` -- `Path.exists()` returns `False`
cleanly for a missing path, no exception, and nothing under the
dropped-privilege uid ever needs `$HOME` for anything else.

**Independently re-verified by me, for real, not just reading the
diff**: fresh `docker compose down -v` + `--build` of the *entire* dev
stack (`postgres`, `redis`, `api`, `web`, all 3 mock tenants) -- all 7
services reach Docker `healthy`. Confirmed directly inside the running
container (`/proc/1/status`) that the real `uvicorn` process (PID 1)
runs as uid/gid 10001, not root, and `GET /ready` returns
`{"database":{"ok":true},"redis":{"ok":true}}` -- a genuine, successful
asyncpg connection under the dropped-privilege uid, which is exactly
the path that was broken. CI green (all 4 checks) on the new PR #15's
HEAD (`9615fb9`). `docs/DECISIONS.md` still append-only (0 deletions);
scope unchanged from the original PR (only `entrypoint-common.sh` plus
its decision entry are new in this round).

Codex review: both retrigger attempts came back
`"status":"failed"`/"You have reached your Codex usage limits for code
reviews" -- the same hard, org-wide cap already hit and confirmed on
Track B's PR earlier in this wave, not something retrying fixes. My own
real `docker compose up` re-verification above is the actual gate for
this fix round, per my own instruction to the track.

**Decision**: APPROVE. Merge PR #15 (replaces the reverted #11).
