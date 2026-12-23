"""phase5 handoff columns and vault entries

Revision ID: f6ec84abd732
Revises: 1a9f0fad7522
Create Date: 2026-12-22 18:21:15.916258

Hand-trimmed from `alembic revision --autogenerate`'s raw output: the
autogenerate pass also "detected" drops of the three LangGraph-owned
`checkpoint*` tables (created by `AsyncPostgresSaver.setup()` at runtime,
never by Alembic -- see docs/ARCHITECTURE.md "Agent graph") and of two
partial unique indexes on `actions`/`messages` (it doesn't model
`postgresql_where` on an existing index, so it saw a "difference" that
isn't one). None of that belongs in this migration; only the real Phase 5
schema change (vault_entries + three new handoffs columns) is kept.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f6ec84abd732'
down_revision: Union[str, None] = '1a9f0fad7522'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'vault_entries',
        sa.Column('pii_type', sa.Text(), nullable=False),
        sa.Column('value_hash', sa.Text(), nullable=False),
        sa.Column('placeholder_index', sa.Integer(), nullable=False),
        sa.Column('ciphertext', sa.Text(), nullable=False),
        sa.Column('tenant_id', sa.UUID(), nullable=False),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name='fk_vault_entries_tenant_id'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'pii_type', 'placeholder_index', name='uq_vault_entries_tenant_placeholder'),
        sa.UniqueConstraint('tenant_id', 'pii_type', 'value_hash', name='uq_vault_entries_tenant_type_hash'),
    )
    op.create_index(op.f('ix_vault_entries_tenant_id'), 'vault_entries', ['tenant_id'], unique=False)
    op.create_index('ix_vault_entries_tenant_type', 'vault_entries', ['tenant_id', 'pii_type'], unique=False)

    handoff_status = sa.Enum('open', 'claimed', 'resolved', name='handoff_status')
    handoff_status.create(op.get_bind(), checkfirst=True)
    op.add_column(
        'handoffs',
        sa.Column('status', handoff_status, server_default='open', nullable=False),
    )
    op.add_column('handoffs', sa.Column('summary', sa.Text(), nullable=True))
    op.add_column('handoffs', sa.Column('claimed_at', sa.DateTime(timezone=True), nullable=True))

    # vault_entries is a tenant-owned table (TenantOwnedMixin) -> same RLS
    # policy every other such table gets (docs/DECISIONS.md D-... / P5-002).
    op.execute("ALTER TABLE vault_entries ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE vault_entries FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON vault_entries
        USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON vault_entries")

    op.drop_column('handoffs', 'claimed_at')
    op.drop_column('handoffs', 'summary')
    op.drop_column('handoffs', 'status')
    op.execute("DROP TYPE IF EXISTS handoff_status")

    op.drop_index('ix_vault_entries_tenant_type', table_name='vault_entries')
    op.drop_index(op.f('ix_vault_entries_tenant_id'), table_name='vault_entries')
    op.drop_table('vault_entries')
