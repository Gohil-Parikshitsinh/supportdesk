#!/usr/bin/env bash
# Deploys one image tag: pulls it (skipping gracefully if it isn't on
# ghcr.io, e.g. local-mode testing with IMAGE_TAG=local), takes a backup,
# runs migrations as a one-shot job, does a rolling restart, health-checks
# `/ready` through Caddy, and automatically rolls back to the last
# successfully deployed tag (recorded in deploy/.last-deployed-tag, never
# committed) if that health check fails within HEALTH_TIMEOUT_SECONDS.
#
# Usage: deploy/deploy.sh <image-tag> [--skip-backup]
#   deploy/deploy.sh v0.1.1
#   deploy/deploy.sh v0.1.0           # same script, used to roll back manually
#
# Run from the repo root on the VPS (or against any Docker host this
# shell's DOCKER_HOST/context points at -- see docs/RUNBOOK.md for the
# simulated-rollback test procedure run against a local Docker host).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${ROOT_DIR}"

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
ENV_FILE="${ENV_FILE:-.env.prod}"
STATE_FILE="${STATE_FILE:-${SCRIPT_DIR}/.last-deployed-tag}"
HEALTH_TIMEOUT_SECONDS="${HEALTH_TIMEOUT_SECONDS:-60}"
HEALTH_POLL_INTERVAL_SECONDS="${HEALTH_POLL_INTERVAL_SECONDS:-2}"

log() { echo "[deploy] $(date -u '+%Y-%m-%dT%H:%M:%SZ') $*"; }

usage() {
    cat <<USAGE
Usage: $(basename "$0") <image-tag> [--skip-backup]

Deploys <image-tag> (api/worker/web/widget/caddy) to the stack described
by ${COMPOSE_FILE} + ${ENV_FILE}. Automatically rolls back to the
previously deployed tag (recorded in ${STATE_FILE}) if the post-deploy
health check fails. See docs/DEPLOY.md "Updates / releases" / "Rollback".
USAGE
}

if [ $# -lt 1 ]; then
    usage
    exit 1
fi
NEW_TAG="$1"
shift || true
SKIP_BACKUP=false
for arg in "$@"; do
    case "${arg}" in
        --skip-backup) SKIP_BACKUP=true ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: ${arg}" >&2; usage; exit 1 ;;
    esac
done

if [ ! -f "${ENV_FILE}" ]; then
    echo "Missing ${ENV_FILE} -- copy .env.prod.example to ${ENV_FILE} and fill in real values first." >&2
    exit 1
fi

# W4D-003: needed in *this* shell (not just passed through to `docker
# compose --env-file`) so sync_role_passwords() below can read
# POSTGRES_OWNER_PASSWORD/POSTGRES_APP_PASSWORD itself -- same
# `source`-the-env-file convention backup.sh/restore.sh already use.
set -a
# shellcheck source=/dev/null
source "${ENV_FILE}"
set +a

DOMAIN_FROM_ENV="$(grep -E '^DOMAIN=' "${ENV_FILE}" | tail -1 | cut -d= -f2- || true)"
DOMAIN="${DOMAIN_FROM_ENV:-localhost}"
HEALTH_URL="https://${DOMAIN}/ready"
CURL_EXTRA_FLAGS=(-fsS -o /dev/null -w "%{http_code}")
if [ "${DOMAIN}" = "localhost" ]; then
    # Local mode's cert is from Caddy's own internal CA.
    CURL_EXTRA_FLAGS+=(-k)
fi

PREVIOUS_TAG=""
if [ -f "${STATE_FILE}" ]; then
    PREVIOUS_TAG="$(cat "${STATE_FILE}")"
fi

compose() {
    IMAGE_TAG="$1" docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" "${@:2}"
}

wait_for_health() {
    local waited=0 code
    while [ "${waited}" -lt "${HEALTH_TIMEOUT_SECONDS}" ]; do
        code="$(curl "${CURL_EXTRA_FLAGS[@]}" "${HEALTH_URL}" 2>/dev/null || echo "000")"
        if [ "${code}" = "200" ]; then
            return 0
        fi
        sleep "${HEALTH_POLL_INTERVAL_SECONDS}"
        waited=$((waited + HEALTH_POLL_INTERVAL_SECONDS))
    done
    return 1
}

compose_project_name() {
    # The project name `docker compose` itself resolves for
    # ${COMPOSE_FILE}/${ENV_FILE} (COMPOSE_PROJECT_NAME if set, else a
    # name derived from the current directory) -- `config` resolves and
    # prints it even when nothing has ever been created or started yet.
    compose "${NEW_TAG}" config --format json 2>/dev/null \
        | grep -m1 '"name"' | sed -E 's/.*"name"[[:space:]]*:[[:space:]]*"([^"]*)".*/\1/'
}

postgres_data_exists() {
    # Codex finding #23 (PR #2): on a genuinely first deploy -- nothing
    # pulled or created yet -- the old unconditional backup step below
    # ran `backup.sh`, which `docker compose exec`s into a running
    # `postgres` container that doesn't exist yet, breaking the very
    # first deploy outright (confirmed by actually running deploy.sh
    # against a brand-new environment below). True ("there's already a
    # database to protect") if a `postgres` container has ever been
    # created for this stack -- `ps -aq` lists stopped ones too, not
    # just running -- or its named volume already holds data from a
    # prior deploy. Both false only on a first deploy. The volume check
    # is scoped to this project's own name, not just the "postgres_data"
    # volume *key* -- docker compose's volume label only names the key,
    # not the project, and multiple unrelated compose projects/hosts can
    # each have their own same-keyed volume (found by actually running
    # this against a host with more than one supportdesk-like project's
    # volumes present and seeing an unscoped filter match the wrong
    # one).
    if [ -n "$(compose "${NEW_TAG}" ps -aq postgres 2>/dev/null)" ]; then
        return 0
    fi
    local project
    project="$(compose_project_name)"
    if [ -n "${project}" ] && [ -n "$(docker volume ls -q --filter "label=com.docker.compose.project=${project}" --filter "label=com.docker.compose.volume=postgres_data" 2>/dev/null)" ]; then
        return 0
    fi
    return 1
}

sync_role_passwords() {
    local tag="$1"
    # Codex finding #26 (PR #8): infra/postgres/init.sql's own ALTER
    # ROLE statements only ever run via Postgres's
    # docker-entrypoint-initdb.d mechanism, which Postgres itself only
    # invokes against a brand-new, empty data directory -- never again
    # once the volume already holds data. A rotated
    # POSTGRES_OWNER_PASSWORD/POSTGRES_APP_PASSWORD in ${ENV_FILE}
    # therefore has *no effect* on an existing deploy's volume
    # (confirmed by actually restarting a real postgres container with
    # a new password against its existing volume and finding the old
    # password still the only one that works -- see docs/RUNBOOK.md).
    # Re-apply both passwords here, unconditionally, on every single
    # deploy (first or upgrade alike) -- idempotent, and the only place
    # a rotated password in ${ENV_FILE} ever actually takes effect on
    # an existing volume. Runs before `migrate` below: migrate connects
    # using DATABASE_OWNER_URL, built from these same env vars, so the
    # role's real password has to already match before it does.
    log "Syncing supportdesk_owner/supportdesk_app role passwords from ${ENV_FILE}..."
    apply_role_passwords "${tag}" "${POSTGRES_OWNER_PASSWORD}" "${POSTGRES_APP_PASSWORD}"
}

apply_role_passwords() {
    local tag="$1" owner_pw="$2" app_pw="$3"
    local sql=""
    [ -n "${owner_pw}" ] && sql+="ALTER ROLE \"${POSTGRES_OWNER_USER:-supportdesk_owner}\" WITH PASSWORD '${owner_pw}'; "
    [ -n "${app_pw}" ] && sql+="ALTER ROLE \"${POSTGRES_APP_USER:-supportdesk_app}\" WITH PASSWORD '${app_pw}'; "
    if [ -z "${sql}" ]; then
        return 0
    fi
    compose "${tag}" exec -T postgres psql -U "${POSTGRES_SUPERUSER:-postgres}" -d "${POSTGRES_DB:-supportdesk}" -v ON_ERROR_STOP=1 -c "${sql}"
}

capture_running_password() {
    # Codex finding on this PR's own W4D-003 commit: if a password
    # rotation's `sync_role_passwords()` above succeeds but `migrate`
    # then fails for an unrelated reason, `deploy_tag` intentionally
    # leaves the *previous* deploy's api/worker containers running
    # untouched -- but by then their in-container DATABASE_URL/
    # DATABASE_OWNER_URL env (fixed at their own container creation
    # time) no longer matches what Postgres will actually authenticate,
    # since the ALTER ROLE above already ran. Reads the password
    # actually embedded in the *currently running* ${3} container's own
    # ${2} env var (if any container exists yet -- empty, correctly, on
    # a first deploy).
    local tag="$1" env_var="$2" service="${3:-api}"
    local cid
    cid="$(compose "${tag}" ps -q "${service}" 2>/dev/null | head -1)"
    if [ -z "${cid}" ]; then
        return 0
    fi
    docker exec "${cid}" sh -c "printf '%s' \"\${${env_var}:-}\"" 2>/dev/null \
        | sed -E 's#^[A-Za-z0-9+.-]+://[^:/@]+:([^@]*)@.*$#\1#'
}

deploy_tag() {
    local tag="$1"
    log "Deploying IMAGE_TAG=${tag}..."
    # --ignore-buildable: every service here also has a `build:` section
    # (for local-mode testing, IMAGE_TAG=local, which was never pushed
    # to ghcr.io) -- this lets a real tag pull normally while a
    # locally-built-and-tagged image is used as-is without erroring.
    compose "${tag}" pull --ignore-buildable 2>/dev/null || true
    log "Starting postgres..."
    compose "${tag}" up -d --wait postgres

    # Codex finding on this PR, round 7: this used to read only `api`.
    # If `api` happens not to be running yet (an earlier, unrelated
    # failure) while `worker` still is, both snapshots came back empty,
    # and the restore step below then wrongly treated that as "first
    # deploy, nothing to protect" -- even though worker was in fact
    # running and about to be stranded on a rotated password the same
    # way. Try `api` first, fall back to `worker`.
    local prev_owner_pw prev_app_pw
    prev_owner_pw="$(capture_running_password "${tag}" DATABASE_OWNER_URL api)"
    [ -z "${prev_owner_pw}" ] && prev_owner_pw="$(capture_running_password "${tag}" DATABASE_OWNER_URL worker)"
    prev_app_pw="$(capture_running_password "${tag}" DATABASE_URL api)"
    [ -z "${prev_app_pw}" ] && prev_app_pw="$(capture_running_password "${tag}" DATABASE_URL worker)"

    sync_role_passwords "${tag}"
    log "Running migrations (one-shot 'migrate' job)..."
    if ! compose "${tag}" run --rm migrate; then
        log "Migration FAILED for ${tag} -- not touching running containers."
        restore_previous_passwords_if_captured "${tag}" "${prev_owner_pw}" "${prev_app_pw}"
        return 1
    fi
    log "Rolling restart: api, worker, web, widget, caddy..."
    # Codex finding on this PR, round 5: this command's own exit status
    # used to go unchecked. If it fails partway -- some, but not all, of
    # these services actually recreated -- any pre-existing container
    # left behind still needs the password restored above just as much
    # as the migrate-failure case does (it's still running on its own
    # old, now-stale-in-Postgres credentials).
    if ! compose "${tag}" up -d --remove-orphans --no-deps api worker web widget caddy; then
        log "Rolling restart FAILED for ${tag} -- some containers may not have been replaced."
        restore_previous_passwords_if_captured "${tag}" "${prev_owner_pw}" "${prev_app_pw}"
        return 1
    fi
}

restore_previous_passwords_if_captured() {
    local tag="$1" prev_owner_pw="$2" prev_app_pw="$3"
    if [ -z "${prev_owner_pw}" ] && [ -z "${prev_app_pw}" ]; then
        # Nothing was running before this deploy attempt (first
        # deploy) -- nothing to protect.
        return 0
    fi
    # Codex finding on this PR, round 6: a partial rollout can leave
    # *some* of api/worker recreated with the new password already
    # baked in, alongside others that were never touched -- confirmed
    # directly: forcing one service in a multi-service `up -d` to fail
    # at container start (a real port conflict, after its image pull
    # already succeeded) left one sibling service already `Up` and
    # another only `Created`, not started. Blindly restoring the
    # pre-deploy password would break whichever container *did* get
    # recreated; keeping the new one would break whichever didn't. Both
    # api and worker get the *same* ${ENV_FILE} snapshot from the one
    # `up` invocation above, so if either was actually recreated it now
    # holds the *same* new password as the other would -- there's no
    # three-way split, only "both still hold the old one" or "they
    # disagree". Re-check both containers' *current* (post-failure)
    # embedded password and only touch Postgres when they still agree
    # with each other (restoring that single, confirmed-shared value,
    # whether that happens to be the pre-deploy password or the new
    # one, whichever both containers actually hold right now) --
    # otherwise this is a genuine split that no single ALTER ROLE value
    # can fix, so it's surfaced loudly instead of guessed at.
    # Codex finding on this PR, round 7: this originally compared only
    # the owner password between api/worker and then applied api's app
    # password unconditionally -- if only POSTGRES_APP_PASSWORD were
    # rotated (owner password unchanged) and a failed rollout recreated
    # api but not worker, the owner-only comparison would call that
    # "agreement" and apply api's new app password while worker was
    # still running on the old one. Compare *both* the owner and app
    # password between the two services; only converge when all four
    # values agree pairwise.
    local cur_api_owner cur_worker_owner cur_api_app cur_worker_app
    cur_api_owner="$(capture_running_password "${tag}" DATABASE_OWNER_URL api)"
    cur_worker_owner="$(capture_running_password "${tag}" DATABASE_OWNER_URL worker)"
    cur_api_app="$(capture_running_password "${tag}" DATABASE_URL api)"
    cur_worker_app="$(capture_running_password "${tag}" DATABASE_URL worker)"
    if [ "${cur_api_owner:-${prev_owner_pw}}" != "${cur_worker_owner:-${prev_owner_pw}}" ] || \
       [ "${cur_api_app:-${prev_app_pw}}" != "${cur_worker_app:-${prev_app_pw}}" ]; then
        log "WARNING: api and worker disagree on their database credentials after this failed deploy (a genuine partial/split rollout) -- NOT guessing which password to apply to Postgres. See docs/RUNBOOK.md 'Rotating POSTGRES_OWNER_PASSWORD/POSTGRES_APP_PASSWORD' and reconcile manually: stop whichever of api/worker is still on the stale credentials, or fix the underlying rollout failure and re-run deploy.sh so both converge on the same (new) password again."
        return 0
    fi
    log "Restoring/syncing Postgres to the role password(s) api and worker currently agree on (after this failed deploy)..."
    apply_role_passwords "${tag}" "${cur_api_owner:-${prev_owner_pw}}" "${cur_api_app:-${prev_app_pw}}"
}

log "Current tag on record: ${PREVIOUS_TAG:-<none>}"

if [ "${SKIP_BACKUP}" = false ] && [ -x "${SCRIPT_DIR}/backup.sh" ]; then
    if postgres_data_exists; then
        # Codex finding on this PR (round 2): if the stack was previously
        # taken down with `docker compose down` (no `-v`), the named
        # `postgres_data` volume survives but the `postgres` *container*
        # does not -- postgres_data_exists() above correctly says "yes,
        # there's data" (it checks the volume too, not just the
        # container), but backup.sh's own `docker compose exec` needs an
        # already-running container, and at this point in the script
        # nothing has started postgres yet. Explicitly (re)start it
        # against that existing volume first -- a no-op wait if it's
        # already running (the common case), and recovers the "stack
        # was `down`'d" case instead of failing the same way #23 did.
        log "Starting postgres (its data already exists) so it can be backed up..."
        compose "${NEW_TAG}" up -d --wait postgres
        log "Taking a pre-deploy backup..."
        if ! "${SCRIPT_DIR}/backup.sh"; then
            log "Backup failed -- aborting deploy before touching anything."
            exit 1
        fi
    else
        log "No existing postgres container or data volume found -- this looks like the first deploy (nothing to back up yet); skipping the pre-deploy backup."
    fi
fi

if ! deploy_tag "${NEW_TAG}"; then
    log "Deploy of ${NEW_TAG} aborted (migration or rollout failure) -- see the log above for which."
    exit 1
fi

log "Waiting up to ${HEALTH_TIMEOUT_SECONDS}s for ${HEALTH_URL} to report healthy..."
if wait_for_health; then
    echo "${NEW_TAG}" >"${STATE_FILE}"
    log "Deploy of ${NEW_TAG} succeeded; health check passed."
    exit 0
fi

log "Health check FAILED for ${NEW_TAG} after ${HEALTH_TIMEOUT_SECONDS}s."

if [ -z "${PREVIOUS_TAG}" ]; then
    log "No previous tag on record -- nothing to roll back to. Manual intervention required."
    exit 1
fi

log "Rolling back to ${PREVIOUS_TAG}..."
if deploy_tag "${PREVIOUS_TAG}" && wait_for_health; then
    echo "${PREVIOUS_TAG}" >"${STATE_FILE}"
    log "Rollback to ${PREVIOUS_TAG} complete."
    exit 1
fi

log "Rollback to ${PREVIOUS_TAG} ALSO failed its health check -- manual intervention required (see docs/RUNBOOK.md)."
exit 2
