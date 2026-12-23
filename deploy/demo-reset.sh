#!/usr/bin/env bash
# Nightly demo reset: wipes all tenant data and reseeds the three demo
# tenants (seed/configs/, seed/docs/) from a clean slate, via the real
# API (api/scripts/seed.py), run inside the already-running `api`
# container. Only meaningful on a deploy that runs the `demo` Compose
# profile (docs/DEPLOY.md) -- a recruiter-facing demo environment, not a
# real multi-tenant production database (this truncates *every* tenant,
# demo or not -- see this script's own guard below).
#
# Usage: deploy/demo-reset.sh
# Schedule nightly via cron/systemd timer, e.g.:
#   0 2 * * * cd /opt/supportdesk && deploy/demo-reset.sh >> /var/log/supportdesk-demo-reset.log 2>&1
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${ROOT_DIR}"

COMPOSE_FILE="docker-compose.prod.yml"
ENV_FILE="${ENV_FILE:-.env.prod}"

log() { echo "[demo-reset] $(date -u '+%Y-%m-%dT%H:%M:%SZ') $*"; }

if [ ! -f "${ENV_FILE}" ]; then
    echo "Missing ${ENV_FILE}." >&2
    exit 1
fi
set -a
# shellcheck source=/dev/null
source "${ENV_FILE}"
set +a

if [ "${DEMO_RESET_CONFIRM:-}" != "yes-wipe-all-tenant-data" ]; then
    cat >&2 <<'EOF'
Refusing to run: this truncates every tenant's data (not just the three
demo tenants -- see this script's header). Set
  DEMO_RESET_CONFIRM=yes-wipe-all-tenant-data
in the environment (or .env.prod) to confirm this is a demo-only
deployment before scheduling this script.
EOF
    exit 1
fi

dc() { docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" "$@"; }

log "Truncating all tenant data..."
dc exec -T postgres psql -U "${POSTGRES_OWNER_USER:-supportdesk_owner}" -d "${POSTGRES_DB:-supportdesk}" \
    -v ON_ERROR_STOP=1 -c "TRUNCATE tenants CASCADE;"

log "Reseeding demo tenants (api/scripts/seed.py, inside the api container)..."
dc exec -T -w /app/api api python scripts/seed.py

log "Demo reset complete."
