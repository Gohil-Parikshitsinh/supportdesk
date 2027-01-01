#!/usr/bin/env bash
# Nightly Postgres backup: `pg_dump` (custom format, compressed) run
# inside the running `postgres` container, written to a host path
# OUTSIDE any Docker volume (so `docker compose down -v` can never take
# backups out with it), with BACKUP_RETENTION_DAYS-day retention.
#
# Usage: deploy/backup.sh
# Schedule nightly via cron or a systemd timer -- see docs/RUNBOOK.md,
# e.g. crontab: 0 3 * * * cd /opt/supportdesk && deploy/backup.sh >> /var/log/supportdesk-backup.log 2>&1
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${ROOT_DIR}"

# W4D-001: overridable (same convention as ENV_FILE below) purely so
# this script, and deploy.sh's own pre-deploy call into it, can be
# exercised against a scratch/throwaway compose project in a test --
# never overridden in a real deploy, where the default is always
# correct.
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
ENV_FILE="${ENV_FILE:-.env.prod}"

if [ ! -f "${ENV_FILE}" ]; then
    echo "Missing ${ENV_FILE}." >&2
    exit 1
fi

set -a
# shellcheck source=/dev/null
source "${ENV_FILE}"
set +a

BACKUP_DIR="${BACKUP_DIR:-/opt/supportdesk/backups}"
BACKUP_RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-7}"
POSTGRES_DB="${POSTGRES_DB:-supportdesk}"
POSTGRES_SUPERUSER="${POSTGRES_SUPERUSER:-postgres}"
TIMESTAMP="$(date -u '+%Y%m%dT%H%M%SZ')"
OUT_FILE="${BACKUP_DIR}/supportdesk-${TIMESTAMP}.dump"

mkdir -p "${BACKUP_DIR}"

echo "[backup] $(date -u '+%Y-%m-%dT%H:%M:%SZ') Dumping ${POSTGRES_DB} -> ${OUT_FILE}"
docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" exec -T postgres \
    pg_dump -U "${POSTGRES_SUPERUSER}" -d "${POSTGRES_DB}" --format=custom --compress=6 \
    >"${OUT_FILE}.tmp"
mv "${OUT_FILE}.tmp" "${OUT_FILE}"
echo "[backup] Wrote $(du -h "${OUT_FILE}" | cut -f1) -> ${OUT_FILE}"

echo "[backup] Pruning backups older than ${BACKUP_RETENTION_DAYS} days..."
find "${BACKUP_DIR}" -maxdepth 1 -name 'supportdesk-*.dump' -mtime "+${BACKUP_RETENTION_DAYS}" -print -delete

echo "[backup] Done. $(find "${BACKUP_DIR}" -maxdepth 1 -name 'supportdesk-*.dump' | wc -l) backup(s) on disk."
