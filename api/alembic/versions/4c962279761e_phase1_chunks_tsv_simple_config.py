"""phase1 chunks tsv simple config

Revision ID: 4c962279761e
Revises: 8ea5627d6fd5
Create Date: 2026-12-22 03:00:12.487454

Phase 1 fixed choice: lexical search must use the 'simple' text search
config, not 'english' (Phase 0's original choice for chunks.tsv), so
Hindi/Gujarati tokens aren't run through the English stemmer/stopword
list. See docs/DECISIONS.md P1-003 for the full rationale -- this
supersedes (rather than edits) the Phase 0 migration that created
chunks.tsv/ix_chunks_tsv_gin.

Rebased onto Phase 2's `8ea5627d6fd5` (originally revised Phase 0's
`fcd2cbf6bc8a` directly) during the `integration` merge -- both phases
branched from phase-0 in parallel and so both revised the same head; see
docs/COORDINATION.md for the merge note. Content unchanged.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '4c962279761e'
down_revision: Union[str, None] = '8ea5627d6fd5'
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
