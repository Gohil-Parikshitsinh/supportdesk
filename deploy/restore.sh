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

# W4D-001: overridable (same convention as ENV_FILE below) purely for
# testing against a scratch/throwaway compose project -- never
# overridden in a real deploy, where the default is always correct.
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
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

# pgvector's extension can only be created by a superuser (infra/postgres/
# init.sql's own comment on D-004/the owner role's limits says as much) --
# a fresh scratch database never has it yet, so create it explicitly
# before pg_restore gets to the dump's own `CREATE EXTENSION`/`chunks`
# statements. Found by actually running a restore into a scratch
# database and hitting "permission denied to create extension" (passing
# `pg_restore --role=...` runs *every* restored statement, including that
# one, as the less-privileged owner role -- not just object ownership as
# the flag's name suggests).
dc exec -T postgres psql -U "${POSTGRES_SUPERUSER}" -d "${TARGET_DB}" -v ON_ERROR_STOP=1 -c \
    "CREATE EXTENSION IF NOT EXISTS vector;"

log "Restoring ${DUMP_BASENAME} into '${TARGET_DB}'..."
dc exec -T postgres pg_restore -U "${POSTGRES_SUPERUSER}" -d "${TARGET_DB}" --no-owner "${CONTAINER_PATH}"

# Codex finding #25 (PR #2): `pg_restore --no-owner` deliberately drops
# the dump's own ALTER OWNER statements, which leaves every restored
# object owned by whoever ran the restore -- here, POSTGRES_SUPERUSER
# (the role psql/pg_restore connects as above), not the app's migration
# role. Left alone, Alembic's own migrations (which run as
# POSTGRES_OWNER_USER, see docs/ARCHITECTURE.md) then fail against a
# restored database with "must be owner of table ..." the next time
# they touch a restored object. `REASSIGN OWNED BY <superuser> TO
# supportdesk_owner` looks like the obvious one-liner here but actually
# fails outright: initdb's own pinned objects in this database (the
# `plpgsql` *language* -- found by running this exact statement against
# a real restored database and reading its error, "cannot reassign
# ownership of objects owned by role postgres because they are
# required by the database system") are also "owned by postgres" and
# REASSIGN OWNED BY has no way to exclude them. Reassign only the
# restored *data* objects instead -- tables/partitioned
# tables/foreign tables, sequences, views, materialized views -- by
# walking pg_class directly and skipping anything that belongs to an
# extension (`pg_depend.deptype = 'e'`, which is what the
# plpgsql/vector objects are, including the `vector` extension's own
# data type/functions -- those stay superuser-owned, same as a normal
# (non-restore) bootstrap via infra/postgres/init.sql, which also never
# reassigns the extension itself). `ALTER TABLE/SEQUENCE/VIEW/
# MATERIALIZED VIEW ... OWNER TO` also automatically reassigns that
# object's own indexes/toast tables along with it (confirmed by
# checking a table's index owner before/after) -- no separate `ALTER
# INDEX ... OWNER TO` is needed, and isn't valid syntax besides.
# Idempotent: re-running is a no-op once ownership already matches.
# Codex finding (PR #11, round 2): this originally only walked
# pg_class, missing SECURITY DEFINER functions like
# `resolve_api_key(text)` (api/alembic/versions/
# fcd2cbf6bc8a_..._row_level_security_and_auth_functions.py, see
# docs/DECISIONS.md D-001) -- created as `supportdesk_owner` by
# Alembic, but left owned by the restoring superuser after
# `pg_restore --no-owner` like everything else, which matters
# specifically *because* it's SECURITY DEFINER: it runs with its
# *owner's* privileges, so a restored database would run this one
# narrow cross-tenant auth lookup with full superuser privileges
# instead of supportdesk_owner's (BYPASSRLS, but otherwise
# unprivileged) ones. Added a second loop over pg_proc, same
# extension-exclusion logic, using `pg_get_function_identity_arguments`
# to build each function/procedure's full signature (needed for
# `ALTER FUNCTION/PROCEDURE ... OWNER TO` to resolve a specific
# overload unambiguously).
# (Plain bash interpolation of the two role names below, not psql's own
# `-v`/`:'var'` substitution -- confirmed by actually trying `-v
# restoring_role=... -c "... :'restoring_role' ..."` against a real
# `psql` first and hitting "syntax error at or near \":\"": psql only
# expands `:'var'` when reading a script file/stdin, never inside a
# single `-c` argument. Both values come from this deploy's own
# trusted ${ENV_FILE}/script default, the same as every other role name
# already interpolated directly elsewhere in this script.)
OWNER_ROLE="${POSTGRES_OWNER_USER:-supportdesk_owner}"
log "Reassigning restored objects to '${OWNER_ROLE}'..."
dc exec -T postgres psql -U "${POSTGRES_SUPERUSER}" -d "${TARGET_DB}" -v ON_ERROR_STOP=1 -c "
DO \$outer\$
DECLARE r RECORD;
BEGIN
    FOR r IN
        SELECT c.oid, n.nspname, c.relname, c.relkind
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE pg_get_userbyid(c.relowner) = '${POSTGRES_SUPERUSER}'
          AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND NOT EXISTS (
              SELECT 1 FROM pg_depend d
              WHERE d.objid = c.oid AND d.deptype = 'e'
          )
    LOOP
        IF r.relkind IN ('r', 'p', 'f') THEN
            EXECUTE format('ALTER TABLE %I.%I OWNER TO %I', r.nspname, r.relname, '${OWNER_ROLE}');
        ELSIF r.relkind = 'S' THEN
            EXECUTE format('ALTER SEQUENCE %I.%I OWNER TO %I', r.nspname, r.relname, '${OWNER_ROLE}');
        ELSIF r.relkind = 'v' THEN
            EXECUTE format('ALTER VIEW %I.%I OWNER TO %I', r.nspname, r.relname, '${OWNER_ROLE}');
        ELSIF r.relkind = 'm' THEN
            EXECUTE format('ALTER MATERIALIZED VIEW %I.%I OWNER TO %I', r.nspname, r.relname, '${OWNER_ROLE}');
        END IF;
    END LOOP;

    FOR r IN
        SELECT p.oid, n.nspname, p.proname, p.prokind,
               pg_get_function_identity_arguments(p.oid) AS args
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE pg_get_userbyid(p.proowner) = '${POSTGRES_SUPERUSER}'
          AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND NOT EXISTS (
              SELECT 1 FROM pg_depend d
              WHERE d.objid = p.oid AND d.deptype = 'e'
          )
    LOOP
        IF r.prokind = 'p' THEN
            EXECUTE format('ALTER PROCEDURE %I.%I(%s) OWNER TO %I', r.nspname, r.proname, r.args, '${OWNER_ROLE}');
        ELSIF r.prokind = 'a' THEN
            -- Codex finding (PR #11, round 4): an aggregate (CREATE
            -- AGGREGATE) is still a pg_proc row, but PostgreSQL
            -- documents a dedicated ALTER AGGREGATE for it -- dispatch
            -- here rather than assuming ALTER FUNCTION covers every
            -- prokind, even though this project has none today.
            EXECUTE format('ALTER AGGREGATE %I.%I(%s) OWNER TO %I', r.nspname, r.proname, r.args, '${OWNER_ROLE}');
        ELSE
            EXECUTE format('ALTER FUNCTION %I.%I(%s) OWNER TO %I', r.nspname, r.proname, r.args, '${OWNER_ROLE}');
        END IF;
    END LOOP;

    -- Codex finding (PR #11, round 2): standalone user-defined types
    -- (enums, domains, ranges) -- e.g. the `handoff_status` enum from
    -- api/alembic/versions/f6ec84abd732_..._handoff_columns_and_vault_
    -- entries.py -- are tracked in pg_type, not pg_class/pg_proc, so
    -- neither loop above reassigns them; left alone they stay owned by
    -- the restoring superuser. typtype 'c' (composite) is deliberately
    -- excluded: every ordinary table/view already has an implicit row
    -- type here too, and that one's ownership already follows its
    -- table/view automatically via the pg_class loop above (same as
    -- indexes -- see that loop's own comment) -- reassigning it again
    -- here would be redundant, not wrong, but 'e'/'d'/'r' covers every
    -- kind of *standalone* type this schema actually defines.
    FOR r IN
        SELECT t.oid, n.nspname, t.typname
        FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE pg_get_userbyid(t.typowner) = '${POSTGRES_SUPERUSER}'
          AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND t.typtype IN ('e', 'd', 'r')
          AND NOT EXISTS (
              SELECT 1 FROM pg_depend d
              WHERE d.objid = t.oid AND d.deptype = 'e'
          )
    LOOP
        EXECUTE format('ALTER TYPE %I.%I OWNER TO %I', r.nspname, r.typname, '${OWNER_ROLE}');
    END LOOP;
END
\$outer\$;
"

dc exec -T postgres rm -f "${CONTAINER_PATH}"
log "Restore of '${TARGET_DB}' from ${DUMP_BASENAME} complete."
