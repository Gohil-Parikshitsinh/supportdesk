"""row level security and auth functions

Revision ID: fcd2cbf6bc8a
Revises: 1621ef4132c8
Create Date: 2026-12-22 01:56:00.161062

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'fcd2cbf6bc8a'
down_revision: Union[str, None] = '1621ef4132c8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Every tenant-owned table (everything except `tenants` itself, which is
# the root entity and carries no tenant_id). See docs/ARCHITECTURE.md.
TENANT_TABLES = [
    "api_keys",
    "tenant_configs",
    "documents",
    "chunks",
    "tools",
    "conversations",
    "messages",
    "actions",
    "handoffs",
    "webhook_endpoints",
    "webhook_deliveries",
    "audit_log",
    "usage_events",
]

APP_ROLE = "supportdesk_app"


def upgrade() -> None:
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # FORCE makes the policy apply to the table owner too, not just
        # other roles -- see docs/ARCHITECTURE.md "Tenant isolation model".
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        # nullif(..., '') matters: once a custom GUC has been set via SET
        # LOCAL / set_config(..., true) at least once on a connection, a
        # later transaction on that same (pooled) connection that never
        # sets it again sees '' from current_setting(..., true), not NULL
        # -- a real Postgres quirk, not a SQLAlchemy artifact (reproduced
        # directly in psql; see docs/DECISIONS.md D-005). Casting ''
        # straight to ::uuid raises an error instead of filtering to zero
        # rows, which would break the fail-closed guarantee for any
        # request that reuses a connection a previous tenant's request
        # used. nullif converts '' to a real NULL first, so the cast is
        # always either a valid uuid or NULL, never an error.
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            """
        )

    # SECURITY DEFINER: the one narrow, read-only cross-tenant lookup auth
    # needs before any app.tenant_id exists for the connection. Runs as
    # supportdesk_owner (BYPASSRLS), returns only what auth needs. See
    # docs/DECISIONS.md D-001.
    op.execute(
        """
        CREATE FUNCTION resolve_api_key(p_key_hash text)
        RETURNS TABLE(key_id uuid, tenant_id uuid, scopes text[], revoked_at timestamptz)
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public
        STABLE
        AS $$
            SELECT id, tenant_id, scopes, revoked_at
            FROM api_keys
            WHERE key_hash = p_key_hash
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION resolve_api_key(text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION resolve_api_key(text) TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS resolve_api_key(text)")
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
