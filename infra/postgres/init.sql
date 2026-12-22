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

CREATE EXTENSION IF NOT EXISTS vector;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'supportdesk_owner') THEN
        CREATE ROLE supportdesk_owner WITH LOGIN PASSWORD 'supportdesk_owner' NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'supportdesk_app') THEN
        CREATE ROLE supportdesk_app WITH LOGIN PASSWORD 'supportdesk_app' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
END
$$;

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
