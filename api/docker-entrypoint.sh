#!/usr/bin/env bash
set -euo pipefail

# Phase 7: in docker-compose.prod.yml, migrations run exactly once in a
# separate one-shot `migrate` service (`alembic upgrade head`) before
# `api`/`worker` start -- running them again from every api/worker
# container on every start/restart/rolling-update is redundant at best
# and a startup-time race at worst. MIGRATE_ON_START defaults to "true"
# so dev (`docker-compose.yml`) and CI, which never set it, keep their
# existing behavior unchanged; docker-compose.prod.yml sets it to
# "false" for api/worker and relies on the `migrate` job instead.
if [ "${MIGRATE_ON_START:-true}" = "true" ]; then
    echo "Running migrations..."
    alembic upgrade head
fi

exec "$@"
