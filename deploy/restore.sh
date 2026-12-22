#!/usr/bin/env bash
# Restores a `pg_dump --format=custom` backup (deploy/backup.sh's output)
# into the running `postgres` service. DESTRUCTIVE: drops and recreates
# the target database first -- see docs/RUNBOOK.md "Restoring from a
# backup" before running this against a real deploy.
#
# Usage: deploy/restore.sh <path-to-backup.dump> [target-db-name]
#   deploy/restore.sh /opt/supportdesk/backups/supportdesk-20260101T030000Z.dump
#   deploy/restore.sh ./backup.dump supportdesk_restore_test   # scratch-DB round trip
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${ROOT_DIR}"

COMPOSE_FILE="docker-compose.prod.yml"
ENV_FILE="${ENV_FILE:-.env.prod}"

if [ $# -lt 1 ]; then
    echo "Usage: $(basename "$0") <path-to-backup.dump> [target-db-name]" >&2
    exit 1
fi
DUMP_FILE="$1"
if [ ! -f "${DUMP_FILE}" ]; then
    echo "No such file: ${DUMP_FILE}" >&2
    exit 1
fi

if [ ! -f "${ENV_FILE}" ]; then
    echo "Missing ${ENV_FILE}." >&2
    exit 1
fi
set -a
# shellcheck source=/dev/null
source "${ENV_FILE}"
set +a

POSTGRES_SUPERUSER="${POSTGRES_SUPERUSER:-postgres}"
TARGET_DB="${2:-${POSTGRES_DB:-supportdesk}}"
DUMP_BASENAME="$(basename "${DUMP_FILE}")"
CONTAINER_PATH="/tmp/${DUMP_BASENAME}"

log() { echo "[restore] $(date -u '+%Y-%m-%dT%H:%M:%SZ') $*"; }

dc() { docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" "$@"; }

log "Copying ${DUMP_FILE} into the postgres container..."
dc cp "${DUMP_FILE}" "postgres:${CONTAINER_PATH}"

log "Dropping and recreating database '${TARGET_DB}'..."
dc exec -T postgres psql -U "${POSTGRES_SUPERUSER}" -d postgres -v ON_ERROR_STOP=1 -c \
    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${TARGET_DB}' AND pid <> pg_backend_pid();"
dc exec -T postgres dropdb -U "${POSTGRES_SUPERUSER}" --if-exists "${TARGET_DB}"
dc exec -T postgres createdb -U "${POSTGRES_SUPERUSER}" -O "${POSTGRES_OWNER_USER:-supportdesk_owner}" "${TARGET_DB}"

log "Restoring ${DUMP_BASENAME} into '${TARGET_DB}'..."
dc exec -T postgres pg_restore -U "${POSTGRES_SUPERUSER}" -d "${TARGET_DB}" --no-owner --role="${POSTGRES_OWNER_USER:-supportdesk_owner}" "${CONTAINER_PATH}"

dc exec -T postgres rm -f "${CONTAINER_PATH}"
log "Restore of '${TARGET_DB}' from ${DUMP_BASENAME} complete."
