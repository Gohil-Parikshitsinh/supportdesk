"""phase6 eval runs table

Revision ID: e5c5d9561841
Revises: f6ec84abd732
Create Date: 2026-12-22 22:05:58.804073

Phase 6 (Evaluation): a platform-level, cross-tenant table that stores
the eval runner's published results -- the same JSON contract committed
to eval/agent/results/<run_id>.json / latest.json. Not tenant-owned (no
tenant_id column, no RLS) -- same precedent as `tenants` itself (see
docs/ARCHITECTURE.md "tenants itself has no RLS") -- a run covers every
tenant's cases at once, there is no single tenant to scope it to, and
only a platform operator (POST /v1/admin/tenants's own
`PLATFORM_ADMIN_TOKEN` bearer scheme) can publish or read one -- see
docs/DECISIONS.md P6-004.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e5c5d9561841'
down_revision: Union[str, None] = 'f6ec84abd732'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'eval_runs',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('run_id', sa.Text(), nullable=False),
        sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('run_id', name='uq_eval_runs_run_id'),
    )
    op.create_index('ix_eval_runs_created_at', 'eval_runs', ['created_at'], unique=False)
    # No RLS: eval_runs is platform-level, not tenant-owned (see module docstring).


def downgrade() -> None:
    op.drop_index('ix_eval_runs_created_at', table_name='eval_runs')
    op.drop_table('eval_runs')
