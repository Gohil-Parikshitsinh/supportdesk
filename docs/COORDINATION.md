# Multi-phase coordination

Tracks the three parallel phase branches, their verification status, and
merge progress into `integration`. Maintained by the master orchestration
agent only (see `prompts/master-agent-prompt.md`). Do not hand-edit from a
phase subagent.

## Status

| Phase | Branch | Worktree | Status | Round | Open issues |
|---|---|---|---|---|---|
| 0 (Foundation) | `phase-0` | (main checkout) | DONE | - | None. Re-verified: 14/14 pytest pass, `make up`/`make seed` clean, CI config present. |
| 1 (Retrieval) | `phase-1-retrieval` | `../supportdesk-phase-1` | IN PROGRESS | 0 | Subagent launched, using alternate ports 5433/6380 for its own dev DB to avoid colliding with Phase 2's use of 5432/6379 |
| 2 (Config + tools) | `phase-2-config-tools` | `../supportdesk-phase-2` | IN PROGRESS | 0 | Subagent launched, using default ports 5432/6379/8000/5173 + 9001-9003 for mock APIs |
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
