# Deploy Guide

Phase 7 deliverable: everything needed to run SupportDesk's production
stack on a single Ubuntu VPS behind Caddy (automatic HTTPS), or locally
in "local mode" (`localhost` + Caddy's internal CA) for testing without a
domain. This file is the step-by-step; `docs/RUNBOOK.md` is what to do
when something breaks; `docs/DEMO.md` is the recorded-demo script.

## Outline

1. [Production topology](#production-topology)
2. [Images](#images)
3. [Environment variables](#environment-variables)
4. [Local mode (no domain, no VPS)](#local-mode-no-domain-no-vps)
5. [VPS prerequisites](#vps-prerequisites)
6. [First deploy](#first-deploy)
7. [DNS](#dns)
8. [Updates / releases](#updates--releases)
9. [Rollback](#rollback)
10. [Backups and restore](#backups-and-restore)
11. [Demo reset](#demo-reset)
12. [Hardening notes](#hardening-notes)

## Production topology

```mermaid
flowchart TB
    subgraph internet["Internet"]
        user["Browser / widget embed"]
    end

    subgraph vps["Single Ubuntu VPS (Docker)"]
        subgraph edge["Only service exposed on 80/443"]
            caddy["Caddy\nautomatic HTTPS, compression,\nsecurity headers, reverse proxy"]
        end

        subgraph internal_net["internal Docker network (no published ports)"]
            web["web\nstatic React app (nginx)"]
            widget["widget\nstatic widget.js (nginx)"]
            api["api\nFastAPI (uvicorn)\nnon-root, /health + /ready"]
            worker["worker\nCelery (ingestion, usage rollup)"]
            migrate["migrate\none-shot job\nalembic upgrade head"]
            postgres[("postgres\npgvector, RLS\nnot published")]
            redis[("redis\nbroker + cache\nnot published")]
            mocks["demo-tenants/*\n(profile: demo)\n3 mock tenant APIs"]
            langfuse["langfuse\n(profile: tracing, optional)"]
        end

        vol_pg[("volume: postgres_data")]
        vol_docs[("volume: documents_data")]
        vol_caddy[("volume: caddy_data/caddy_config\nTLS certs")]
    end

    user -->|HTTPS 443| caddy
    caddy -->|"/"| web
    caddy -->|"/widget.js"| widget
    caddy -->|"/api, /v1/*, WS /v1/*/ws"| api
    caddy -->|"/demo-tenants/*"| mocks
    api --> postgres
    api --> redis
    worker --> postgres
    worker --> redis
    migrate --> postgres
    postgres --- vol_pg
    api --- vol_docs
    worker --- vol_docs
    caddy --- vol_caddy
```

Only Caddy publishes ports (80 for ACME HTTP-01 + redirect, 443 for
HTTPS). Postgres, Redis, the worker and the mock tenant APIs never bind
a host port in `docker-compose.prod.yml` — see `docs/DECISIONS.md`
P7-002.

## Images

See "Image sizes" in the PR report for the as-built numbers. Build
targets: `api`, `worker` (root `Dockerfile`, multi-stage, shared base),
`web` (`web/Dockerfile`), `widget` (`widget/Dockerfile`, new), mock
tenants (`mock-tenants/Dockerfile`, one shared build, three `TENANT_DIR`
args). All run as a non-root user, all declare a `HEALTHCHECK`, all are
pinned to a `mirror.gcr.io/...` base per `docs/DECISIONS.md` D-004, and
all get `org.opencontainers.image.{version,revision,source}` labels at
build time (git SHA / tag).

## Environment variables

Copy `.env.prod.example` to `.env.prod` on the VPS (or next to
`docker-compose.prod.yml` for local-mode testing) and fill in real
values -- **never commit `.env.prod`**. Key groups (see the file itself
for the full list with inline comments):

| Variable | Required | Notes |
|---|---|---|
| `DOMAIN` | yes | `localhost` for local mode; a real domain with DNS already pointed here otherwise |
| `ACME_EMAIL` | prod only | Let's Encrypt expiry notices; ignored in local mode |
| `IMAGE_TAG` | yes | A released `vX.Y.Z` tag, or `local` to build from source |
| `GHCR_NAMESPACE` | yes | Defaults to this repo's own ghcr.io path |
| `POSTGRES_*` | yes | Bootstrap superuser + the two app roles (`infra/postgres/init.sql`) -- generate real random passwords |
| `PLATFORM_ADMIN_TOKEN` | yes | Bearer secret for `POST /v1/admin/tenants` -- `openssl rand -hex 32` |
| `SECRETS_KEY` | yes | Fernet key for secrets-at-rest -- `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `CORS_ORIGINS` | yes | JSON array of the real origin(s), e.g. `["https://your-domain.example"]` |
| `LLM_PROVIDER`/`LLM_*` | yes | `fake` for a dependency-free first deploy; `openai_compatible`/`anthropic` + a real key for a live demo |
| `LANGFUSE_*` | no | Leave unset to skip tracing entirely (falls back silently -- see `docs/DECISIONS.md` P5-006) |
| `KAPDA_CO_MOCK_TOKEN` etc. | `demo` profile only | Bearer tokens for the three mock tenant APIs |
| `RATE_LIMIT_*`/`BODY_LIMIT_*` | no | Sane defaults baked into `docker-compose.prod.yml`; override to tune |
| `BACKUP_DIR`/`BACKUP_RETENTION_DAYS` | yes for backups | A host path outside any Docker volume |

## Local mode (no domain, no VPS)

`DOMAIN=localhost` (the default in `.env.prod.example`) makes Caddy
issue a locally-trusted certificate from its own internal CA instead of
attempting ACME — see `deploy/caddy/Caddyfile` and `docs/DECISIONS.md`
P7-006. This is how this PR's "Validate locally" step, and anyone
without a VPS yet, exercise the exact same Compose stack and Caddyfile
that production uses:

```bash
cp .env.prod.example .env.prod
# edit .env.prod: fill in every *_PASSWORD/*_TOKEN/SECRETS_KEY/PLATFORM_ADMIN_TOKEN
# placeholder with a real value; leave DOMAIN=localhost

# Build every image locally and tag it to match .env.prod's IMAGE_TAG (local):
docker build -t ${GHCR_NAMESPACE}/api:local    --target api    .
docker build -t ${GHCR_NAMESPACE}/worker:local --target worker .
docker build -t ${GHCR_NAMESPACE}/web:local    -f web/Dockerfile    web
docker build -t ${GHCR_NAMESPACE}/widget:local -f widget/Dockerfile widget
docker build -t ${GHCR_NAMESPACE}/caddy:local  -f deploy/caddy/Dockerfile deploy/caddy

docker compose -f docker-compose.prod.yml --env-file .env.prod up -d
curl -k https://localhost/ready
```

(`docker compose build` is not used here deliberately -- see the note at
the top of `docker-compose.prod.yml`; building each image directly with
`docker build` is also exactly what `deploy.sh`/the release pipeline do,
just pre-tagged and pushed to `ghcr.io` instead of built locally.)

## VPS prerequisites

`deploy/bootstrap-vps.sh` (see that script's header) installs Docker,
configures `ufw` (22/80/443 only), enables unattended security upgrades,
and creates a non-root `deploy` user in the `docker` group:

```bash
scp deploy/bootstrap-vps.sh root@<vps-ip>:/root/
ssh root@<vps-ip> 'bash /root/bootstrap-vps.sh'
```

## First deploy

```bash
ssh deploy@<vps-ip>
git clone https://github.com/Gohil-Parikshitsinh/supportdesk.git /opt/supportdesk
cd /opt/supportdesk
git checkout <release-tag>              # e.g. v0.1.0
cp .env.prod.example .env.prod
vi .env.prod                            # fill in every placeholder for real
deploy/deploy.sh <release-tag>
```

`deploy.sh` pulls that tag's images, takes a backup (skipped on this
first deploy -- there's no existing database yet to back up, see
`docs/DECISIONS.md` W4D-003), syncs the `supportdesk_owner`/
`supportdesk_app` role passwords from `.env.prod`, runs migrations as a
one-shot job, starts everything, and health-checks
`https://$DOMAIN/ready` -- see `docs/RUNBOOK.md` if that check fails.

Optional profiles, added to every `docker compose ... up -d` /
`deploy.sh` invocation as `--profile demo`/`--profile tracing` (either
or both):
- `demo`: the three mock tenant APIs, routed at `/demo-tenants/*`.
- `tracing`: self-hosted Langfuse (not yet routed by Caddy -- reach it
  with an SSH tunnel; see `docs/DECISIONS.md` P5-006 and this PR's
  "Open questions / risks").

## DNS

Point an `A`/`AAAA` record for `$DOMAIN` at the VPS's public IP *before*
the first deploy (ACME's HTTP-01 challenge needs port 80 reachable at
that name from the public internet).

## Updates / releases

```bash
git tag v0.1.1 && git push origin v0.1.1
```

`.github/workflows/release.yml` builds every image, generates an SBOM,
scans with Trivy (fails on a CRITICAL finding), pushes to `ghcr.io`
tagged `v0.1.1` and `<git-sha>`, and publishes a GitHub Release with an
auto-generated changelog. Then, on the VPS:

```bash
cd /opt/supportdesk && git pull
deploy/deploy.sh v0.1.1
```

## Rollback

Automatic: `deploy.sh` health-checks `/ready` after every deploy and, on
failure, redeploys the last tag that was itself successfully deployed
(tracked in `deploy/.last-deployed-tag`, never committed) -- see
`docs/RUNBOOK.md` "deploy.sh failed and rolled back" for what to check
afterward. Manual: `deploy/deploy.sh <previous-tag>` (same script, just
naming an older tag).

## Backups and restore

```bash
deploy/backup.sh          # one-off; schedule nightly via cron/systemd (see its header)
deploy/restore.sh /opt/supportdesk/backups/supportdesk-<timestamp>.dump
```

`pg_dump --format=custom`, written outside any Docker volume so
`docker compose down -v` can never take backups out with it;
`BACKUP_RETENTION_DAYS` (default 7) controls pruning. `restore.sh` is
destructive (drops + recreates the target database) -- after
`pg_restore --no-owner`, it also reassigns every restored table/
sequence/view back to `supportdesk_owner` (`pg_restore --no-owner`
otherwise leaves them owned by whichever role ran the restore -- see
`docs/DECISIONS.md` W4D-004). Pass a second
argument to restore into a scratch database name instead for a
round-trip test.

## Demo reset

```bash
DEMO_RESET_CONFIRM=yes-wipe-all-tenant-data deploy/demo-reset.sh
```

Truncates **all** tenant data and reseeds the three demo tenants via the
real API (`api/scripts/seed.py`, run inside the `api` container).
Refuses to run without that explicit confirmation env var, since it
wipes every tenant, not just the demo ones -- only schedule this nightly
on a dedicated, recruiter-facing demo deployment, never a real
multi-tenant one.

## Hardening notes

- Every image runs as a non-root user; Caddy binds 80/443 via a granted
  Linux capability (`CAP_NET_BIND_SERVICE`), not by running as root --
  see `docs/DECISIONS.md` P7-003. The `api`/`worker` images' own
  container starts as root for one brief, idempotent step (fixing up an
  existing `documents_data` volume's ownership if it doesn't already
  match the non-root app user, needed when upgrading from an older
  image generation -- see `docs/DECISIONS.md` W4D-002) and drop to the
  non-root user themselves, via their `docker-entrypoint.sh`, before the
  real `uvicorn`/`celery` process ever runs.
- `api/app/middleware/` adds request IDs, security headers
  (HSTS/X-Frame-Options/etc.), Redis-backed rate limiting (per API key
  and per IP, on the chat and auth-sensitive endpoint groups), and a
  request-body size cap -- see `docs/DECISIONS.md` P7-004/P7-005 and
  that package's own module docstrings.
- Postgres/Redis/the worker/the mock tenant APIs never publish a host
  port -- see `docs/DECISIONS.md` P7-002.
- See `docs/DECISIONS.md`'s full "Phase 7" section for every other
  non-obvious choice made along the way.
