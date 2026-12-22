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

See `.env.prod.example` for the full list with placeholders and
comments; never commit a real `.env.prod`.

## Local mode (no domain, no VPS)

`DOMAIN=localhost` (the default in `.env.prod.example`) makes Caddy
issue a locally-trusted certificate from its own internal CA instead of
attempting ACME — see `deploy/caddy/Caddyfile`. This is how this PR's
"Validate locally" step and anyone without a VPS yet can exercise the
exact same Compose stack and Caddyfile that production uses.

## VPS prerequisites

`deploy/bootstrap-vps.sh` (see that script's header) installs Docker,
configures `ufw` (22/80/443 only), enables unattended security upgrades,
and creates a non-root `deploy` user in the `docker` group.

## First deploy

`deploy/deploy.sh <tag>` — see that script's header and
`docs/RUNBOOK.md` for exact steps and what each flag does.

## DNS

Point an `A`/`AAAA` record for `$DOMAIN` at the VPS's public IP before
first deploy (ACME HTTP-01 needs port 80 reachable at that name).

## Updates / releases

Push a `v*` tag -> `.github/workflows/release.yml` builds, scans and
pushes images to `ghcr.io` -> on the VPS, `deploy/deploy.sh <new-tag>`.

## Rollback

Automatic on a failed post-deploy health check (`deploy.sh`); manual via
`deploy/deploy.sh <previous-tag>`.

## Backups and restore

Nightly `pg_dump` via `deploy/backup.sh` (cron/systemd timer), 7-day
retention, `deploy/restore.sh <file>` to restore.

## Demo reset

`deploy/demo-reset.sh` (nightly cron/systemd timer, `demo` profile only)
re-seeds the three demo tenants from a clean slate.

## Hardening notes

See `docs/DECISIONS.md` P7-* and `docs/RUNBOOK.md`.
