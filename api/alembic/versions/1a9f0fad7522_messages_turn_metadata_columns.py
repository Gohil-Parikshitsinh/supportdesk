"""messages turn metadata columns

Revision ID: 1a9f0fad7522
Revises: 60db2b481e0e
Create Date: 2026-12-22 05:41:28.141405

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '1a9f0fad7522'
down_revision: Union[str, None] = '60db2b481e0e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Hand-trimmed, same as a75445504087 and 56783be3107f -- see P4-004.


def upgrade() -> None:
    op.add_column('messages', sa.Column('confidence', sa.Numeric(precision=4, scale=3), nullable=True))
    op.add_column('messages', sa.Column('grounding_score', sa.Numeric(precision=4, scale=3), nullable=True))
    op.add_column('messages', sa.Column('handed_off', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('messages', sa.Column('handoff_reason', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('messages', 'handoff_reason')
    op.drop_column('messages', 'handed_off')
    op.drop_column('messages', 'grounding_score')
    op.drop_column('messages', 'confidence')
