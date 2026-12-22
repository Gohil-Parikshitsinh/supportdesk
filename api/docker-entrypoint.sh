#!/usr/bin/env bash
set -euo pipefail

echo "Running migrations..."
alembic upgrade head

exec "$@"
