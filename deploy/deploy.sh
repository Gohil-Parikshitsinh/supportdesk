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

COMPOSE_FILE="docker-compose.prod.yml"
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

deploy_tag() {
    local tag="$1"
    log "Deploying IMAGE_TAG=${tag}..."
    # --ignore-buildable: every service here also has a `build:` section
    # (for local-mode testing, IMAGE_TAG=local, which was never pushed
    # to ghcr.io) -- this lets a real tag pull normally while a
    # locally-built-and-tagged image is used as-is without erroring.
    compose "${tag}" pull --ignore-buildable 2>/dev/null || true
    log "Running migrations (one-shot 'migrate' job)..."
    if ! compose "${tag}" run --rm migrate; then
        log "Migration FAILED for ${tag} -- not touching running containers."
        return 1
    fi
    log "Rolling restart: api, worker, web, widget, caddy..."
    compose "${tag}" up -d --remove-orphans --no-deps api worker web widget caddy
}

log "Current tag on record: ${PREVIOUS_TAG:-<none>}"

if [ "${SKIP_BACKUP}" = false ] && [ -x "${SCRIPT_DIR}/backup.sh" ]; then
    log "Taking a pre-deploy backup..."
    if ! "${SCRIPT_DIR}/backup.sh"; then
        log "Backup failed -- aborting deploy before touching anything."
        exit 1
    fi
fi

if ! deploy_tag "${NEW_TAG}"; then
    log "Deploy of ${NEW_TAG} aborted (migration failure) -- no containers were restarted."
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
