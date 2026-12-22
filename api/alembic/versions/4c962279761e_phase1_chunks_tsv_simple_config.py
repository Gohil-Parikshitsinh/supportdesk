"""phase1 chunks tsv simple config

Revision ID: 4c962279761e
Revises: fcd2cbf6bc8a
Create Date: 2026-12-22 03:00:12.487454

Phase 1 fixed choice: lexical search must use the 'simple' text search
config, not 'english' (Phase 0's original choice for chunks.tsv), so
Hindi/Gujarati tokens aren't run through the English stemmer/stopword
list. See docs/DECISIONS.md P1-003 for the full rationale -- this
supersedes (rather than edits) the Phase 0 migration that created
chunks.tsv/ix_chunks_tsv_gin.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '4c962279761e'
down_revision: Union[str, None] = 'fcd2cbf6bc8a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunks_tsv_gin")
    op.execute("ALTER TABLE chunks DROP COLUMN tsv")
    op.execute(
        "ALTER TABLE chunks ADD COLUMN tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED"
    )
    op.execute("CREATE INDEX ix_chunks_tsv_gin ON chunks USING gin (tsv)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunks_tsv_gin")
    op.execute("ALTER TABLE chunks DROP COLUMN tsv")
    op.execute(
        "ALTER TABLE chunks ADD COLUMN tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('english', content)) STORED"
    )
    op.execute("CREATE INDEX ix_chunks_tsv_gin ON chunks USING gin (tsv)")
