# Runbook

Common failures on the production stack (`docker-compose.prod.yml` +
Caddy) and what to do about each. For the step-by-step deploy itself see
`docs/DEPLOY.md`; for the demo script, `docs/DEMO.md`.

All commands below assume you're in the repo root on the VPS (or against
a Docker host your shell is pointed at), with `.env.prod` present.

## Quick diagnostics

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod ps
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f --tail=200 api
curl -sk https://localhost/ready   # or https://$DOMAIN/ready from outside
```

`/ready` (unlike `/health`) actually checks Postgres and Redis
connectivity -- see `api/app/routers/health.py`. A 503 there with both
checks `false` almost always means the database/Redis containers aren't
up yet or the network between them and `api` is broken, not that the
API process itself crashed.

## `deploy.sh` failed and rolled back

**Symptom**: `deploy/deploy.sh vX.Y.Z` printed `Rollback to <previous
tag> complete` and exited non-zero.

**What happened**: the new tag's post-deploy `/ready` check didn't
return `200` within `HEALTH_TIMEOUT_SECONDS` (default 60s), so
`deploy.sh` redeployed the previously-recorded tag automatically. The
site should already be back on the old, working version.

**What to do**:
1. Confirm it's actually back: `curl -sk https://$DOMAIN/ready`.
2. Find out why the new tag failed: `docker compose -f
   docker-compose.prod.yml --env-file .env.prod logs api worker migrate
   --tail=200` (the `migrate` one-shot job's logs are the first thing to
   check -- a failed migration is the most common cause; `deploy.sh`
   itself refuses to touch running containers at all if `migrate` fails,
   so a rollback specifically means migrate succeeded but `/ready`
   still failed afterward, e.g. a bad `LLM_API_KEY`, a typo'd env var,
   or the new image itself crashing on start).
3. Fix the root cause, then re-run `deploy/deploy.sh vX.Y.Z` once you
   believe it's fixed -- never retry blindly in a loop.

## Rollback also failed ("manual intervention required")

**Symptom**: `deploy.sh` exits with code `2` and "Rollback to
`<tag>` ALSO failed its health check".

**What happened**: neither the new tag nor the last known-good tag is
currently healthy -- likely a shared dependency broke (Postgres/Redis
down, a bad `.env.prod` value that affects every tag, disk full).

**What to do**:
1. Check Postgres/Redis directly first (they're outside both tags'
   control): `docker compose -f docker-compose.prod.yml --env-file
   .env.prod ps postgres redis` and their logs.
2. Check disk space: `df -h` -- a full disk on the VPS breaks
   everything indiscriminately (see "Disk full" below).
3. Once the underlying issue is fixed, re-run `deploy/deploy.sh
   <last-known-good-tag>` manually (same script, just naming an older
   tag) to confirm recovery before trying the new one again.

## Disk full

**Symptom**: containers crash-looping, Postgres refusing writes, Docker
build/pull failures mentioning "no space left on device".

**What to do**:
```bash
df -h
docker system df
docker builder prune -af          # safe: only build cache
docker image prune -af            # removes unused images -- check first
find /opt/supportdesk/backups -name 'supportdesk-*.dump' -mtime +7      # should already be auto-pruned by backup.sh
```
If backups are the culprit, check `BACKUP_RETENTION_DAYS` in
`.env.prod` and that `deploy/backup.sh` is actually running on its
schedule (not silently failing) -- see "Backups aren't running" below.

## A chat turn hangs or times out

1. `GET /ready` -- if `redis` is unhealthy, Celery (the worker) can't be
   reached and the agent graph's retrieval/tool round trips will hang.
2. Check the worker is actually running and not crash-looping:
   `docker compose -f docker-compose.prod.yml --env-file .env.prod ps worker`
   and its logs.
3. If `LLM_PROVIDER` is `openai_compatible`/`anthropic`, check
   `LLM_API_KEY`/`LLM_BASE_URL` are correct and that the VPS can reach
   that provider's API (outbound network/firewall).
4. `WS /v1/chat/ws` specifically: confirm Caddy is actually proxying the
   WebSocket upgrade -- `curl -sk -i -N -H "Connection: Upgrade" -H
   "Upgrade: websocket" ... https://$DOMAIN/v1/chat/ws` should return a
   `101`, not a plain `200`/`404`.

## Rate limiting (429) during a demo or load test

`api/app/middleware/rate_limit.py` -- per-API-key and per-IP, for
`/v1/chat/*` and `/v1/admin`+`/v1/api-keys`. If a demo/load test is
legitimately hammering the chat endpoint faster than the configured
budget, raise `RATE_LIMIT_CHAT_PER_KEY`/`RATE_LIMIT_CHAT_PER_IP` in
`.env.prod` and restart `api` (`docker compose -f
docker-compose.prod.yml --env-file .env.prod up -d --no-deps api`), or
set `RATE_LIMIT_ENABLED=false` temporarily. Never disable it long-term
on a public demo.

## Backups aren't running / restoring one

- Check the cron/systemd timer is actually installed and firing:
  `crontab -l` (or `systemctl list-timers | grep supportdesk`) and
  `/var/log/supportdesk-backup.log`.
- `deploy/backup.sh` writes to `BACKUP_DIR` (default
  `/opt/supportdesk/backups`), **outside** any Docker volume, specifically
  so `docker compose down -v` can never delete a backup with it.
- To restore: `deploy/restore.sh /opt/supportdesk/backups/<file>.dump`
  -- **destructive**, drops and recreates the target database first.
  Always test a restore against a scratch database name first if you're
  unsure (`deploy/restore.sh <file> supportdesk_restore_test`).

## Caddy certificate issues

- **Local mode** (`DOMAIN=localhost`): Caddy uses its own internal CA,
  not ACME -- a browser warning is expected; `curl -k`/`--insecure` (or
  trust the CA locally: it's written into the `caddy_data` volume) for
  scripted checks.
- **Real domain, ACME fails**: almost always DNS not yet pointed at the
  VPS, or port 80 not reachable from the internet (ACME HTTP-01 needs
  it) -- check `ufw status` and the DNS record, then `docker compose -f
  docker-compose.prod.yml --env-file .env.prod logs caddy` for the exact
  ACME error.

## Demo reset didn't run / demo tenants look stale

`deploy/demo-reset.sh` refuses to run without
`DEMO_RESET_CONFIRM=yes-wipe-all-tenant-data` set (it truncates *all*
tenant data, by design -- see the script's header) -- this is
intentional on anything but a dedicated demo deployment. Check its
cron/timer log the same way as backups above.

## Rotating `POSTGRES_OWNER_PASSWORD`/`POSTGRES_APP_PASSWORD`

**Important**: `infra/postgres/init.sql` (where these two passwords
are actually set via `ALTER ROLE`) only ever runs via Postgres's own
`docker-entrypoint-initdb.d` mechanism, which Postgres itself only
invokes against a brand-new, empty `postgres_data` volume -- editing
these two values in `.env.prod` and just restarting the `postgres`
container does **nothing** on an existing volume (confirmed directly:
see `docs/DECISIONS.md` W4D-003).

To actually rotate either password on a running deploy:
1. Edit `.env.prod` with the new value(s).
2. Run `deploy/deploy.sh <current-tag>` (the same tag you're already
   on is fine -- this isn't a version upgrade). `deploy.sh` now runs an
   explicit `ALTER ROLE ... WITH PASSWORD` step against the running
   `postgres` service on *every* deploy, before `migrate`/`api`/`worker`
   ever connect with it -- see `docs/DECISIONS.md` W4D-003.
3. Confirm: `docker compose -f docker-compose.prod.yml --env-file
   .env.prod exec postgres psql -U supportdesk_owner -d supportdesk -c
   'select 1;'` using the new password should succeed; the old password
   should now fail.

Never hand-edit `.env.prod`'s passwords without then running
`deploy.sh` -- the role's actual password and the value Postgres will
authenticate against only ever change together, through that one path.

## First deploy logged "skipping the pre-deploy backup"

Expected, not an error: `deploy.sh` only takes a pre-deploy backup when
a `postgres` container or its data volume already exists for this
compose project -- on a genuinely first deploy there's nothing yet for
`backup.sh` to dump (it would otherwise fail trying to `exec` into a
`postgres` container that was never created -- see `docs/DECISIONS.md`
W4D-003). Every deploy after the first one takes a backup as before.

## `/data/documents` permission denied after upgrading to a non-root image

Only relevant if you're running an image built before the API/worker
Dockerfiles pre-created `/data/documents` as the non-root `appuser` (or
any other image generation that left that volume `root:root`-owned).
Current images fix this themselves on every container start --
`docker-entrypoint.sh` starts as root just long enough to `chown` the
mount if its ownership doesn't already match uid 10001, then drops
privileges before `uvicorn`/`celery` ever runs -- see
`docs/DECISIONS.md` W4D-002. Nothing to do here other than redeploying;
if it's still failing, check `docker compose -f docker-compose.prod.yml
--env-file .env.prod logs api worker` for the entrypoint's own log line
naming the actual uid it found.
