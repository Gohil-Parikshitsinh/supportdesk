-- Bootstrap script: runs once, as the Postgres superuser bootstrap account
-- (never used by the app). Creates the pgvector extension (requires
-- superuser in this image build) and the two application roles described
-- in docs/ARCHITECTURE.md: an owner/migration role that owns every table,
-- and an app role with no BYPASSRLS used by the API and worker.
--
-- supportdesk_owner has BYPASSRLS. This is intentional and narrow: every
-- tenant table has FORCE ROW LEVEL SECURITY, which (unlike plain ENABLE)
-- applies policies to the table owner too, so without BYPASSRLS the owner
-- could not run the SECURITY DEFINER function auth needs (resolve_api_key,
-- see docs/DECISIONS.md D-001) to look up a key's tenant across all
-- tenants before any tenant context exists. supportdesk_owner is never
-- used to serve a request directly (see docs/ARCHITECTURE.md) — only
-- Alembic migrations and this one narrow function run as it. The app role
-- itself never has BYPASSRLS, which is the actual isolation boundary.
--
-- Idempotent: safe to run again (e.g. docker-entrypoint-initdb.d only runs
-- it on first volume init, but CI re-runs it against a fresh service
-- container each time).
--
-- Wave 3 (W3A-002): the two role passwords used to be hardcoded literal
-- strings ('supportdesk_owner' / 'supportdesk_app'), regardless of the
-- POSTGRES_OWNER_PASSWORD / POSTGRES_APP_PASSWORD env vars that
-- docker-compose.yml / docker-compose.prod.yml / .env.example /
-- .env.prod.example all already wired into the *app's* DATABASE_URL /
-- DATABASE_OWNER_URL -- a real production-deploy gap (see
-- docs/DECISIONS.md's "Open risk" entry right before this one, and
-- W3A-002 below for the fix). This now reads both passwords from the
-- environment via psql's `\getenv` (psql >= 10; this image's bundled
-- psql is 16), which works identically whether this file is invoked by
-- docker-entrypoint-initdb.d (the container's own environment, set from
-- the `postgres` service's `environment:` block in both compose files)
-- or directly (`psql -f infra/postgres/init.sql`, e.g. CI's own
-- bootstrap step in .github/workflows/ci.yml, which sets the same two
-- vars in its job `env:`) -- in both cases it's simply the OS
-- environment of the process `psql` itself runs in. Fails fast with a
-- clear error (and a non-zero exit, which aborts container startup
-- under docker-entrypoint-initdb.d's `set -e`) if either is unset, so a
-- misconfigured production deploy never silently falls back to a
-- guessable hardcoded password. `\set ON_ERROR_STOP on` is set
-- explicitly here (not just relied upon from the caller, e.g.
-- docker_process_sql's own `-v ON_ERROR_STOP=1`) because this script is
-- also invoked directly, without that flag, by CI
-- (.github/workflows/ci.yml's "Bootstrap roles" step) -- a deliberate
-- `RAISE EXCEPTION` inside `\if`/`\endif` is the actual fail-fast
-- mechanism (this psql version's `\quit` does not support an exit-code
-- argument, confirmed by testing it directly -- it always exits 0).

\set ON_ERROR_STOP on

\getenv owner_password POSTGRES_OWNER_PASSWORD
\getenv app_password POSTGRES_APP_PASSWORD

\if :{?owner_password}
\else
DO $$ BEGIN
    RAISE EXCEPTION 'POSTGRES_OWNER_PASSWORD is not set -- see .env.example / .env.prod.example (docs/DECISIONS.md W3A-002). Refusing to create supportdesk_owner with no password.';
END $$;
\endif

\if :{?app_password}
\else
DO $$ BEGIN
    RAISE EXCEPTION 'POSTGRES_APP_PASSWORD is not set -- see .env.example / .env.prod.example (docs/DECISIONS.md W3A-002). Refusing to create supportdesk_app with no password.';
END $$;
\endif

CREATE EXTENSION IF NOT EXISTS vector;

-- CREATE ROLE only when missing (first boot against a fresh volume);
-- ALTER ROLE always runs afterward so the password stays in sync with
-- the environment even if this script is ever re-run against a volume
-- where the role already exists (e.g. CI's services.postgres container,
-- restarted with a different POSTGRES_OWNER_PASSWORD between runs).
SELECT format(
    'CREATE ROLE supportdesk_owner WITH LOGIN PASSWORD %L NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE',
    :'owner_password'
)
WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'supportdesk_owner')
\gexec

ALTER ROLE supportdesk_owner WITH PASSWORD :'owner_password';

SELECT format(
    'CREATE ROLE supportdesk_app WITH LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE',
    :'app_password'
)
WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'supportdesk_app')
\gexec

ALTER ROLE supportdesk_app WITH PASSWORD :'app_password';

ALTER DATABASE supportdesk OWNER TO supportdesk_owner;
GRANT ALL ON SCHEMA public TO supportdesk_owner;
GRANT CONNECT ON DATABASE supportdesk TO supportdesk_app;
GRANT USAGE ON SCHEMA public TO supportdesk_app;

-- Tables/sequences created later by Alembic (running as supportdesk_owner)
-- automatically grant to supportdesk_app via these default privileges.
ALTER DEFAULT PRIVILEGES FOR ROLE supportdesk_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO supportdesk_app;
ALTER DEFAULT PRIVILEGES FOR ROLE supportdesk_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO supportdesk_app;
