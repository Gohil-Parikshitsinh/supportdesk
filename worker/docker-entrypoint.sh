#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=../infra/docker/entrypoint-common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../infra/docker/entrypoint-common.sh"
# Codex finding #24 (PR #6): fixes up an existing root-owned
# /data/documents volume (if any) and re-execs this script as the
# non-root app user before anything else runs. A no-op, and returns
# immediately, once already non-root. Unlike api/docker-entrypoint.sh,
# the worker never runs `alembic upgrade head` itself (nothing ever set
# MIGRATE_ON_START for it before this file existed, and it shouldn't
# start now -- migrations run once, from the one-shot `migrate` job /
# the api container, see docs/ARCHITECTURE.md and docker-compose*.yml).
fix_documents_ownership_and_drop_privileges "$@"

exec "$@"
