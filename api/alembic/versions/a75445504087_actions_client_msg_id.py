"""actions client_msg_id

Revision ID: a75445504087
Revises: 56783be3107f
Create Date: 2026-12-22 05:38:22.959428

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a75445504087'
down_revision: Union[str, None] = '56783be3107f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Hand-trimmed from the raw `alembic revision --autogenerate` output:
# dropped everything it proposed for the `checkpoints`/`checkpoint_writes`/
# `checkpoint_blobs`/`checkpoint_migrations` tables (owned by
# langgraph-checkpoint-postgres's own `AsyncPostgresSaver.setup()`, not by
# any SQLAlchemy model here -- see app/agent/checkpointer.py and
# docs/DECISIONS.md P4-003; autogenerate only sees them as "extra" tables
# to drop because they aren't declared on `Base.metadata`) and the two
# partial unique indexes from the previous migration (hand-written raw
# SQL, invisible to autogenerate's model diff for the same reason -- it
# proposed dropping and not recreating them, which would have silently
# removed the idempotency guarantee).


def upgrade() -> None:
    op.add_column('actions', sa.Column('client_msg_id', sa.Text(), nullable=True))
    op.create_index(op.f('ix_actions_client_msg_id'), 'actions', ['client_msg_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_actions_client_msg_id'), table_name='actions')
    op.drop_column('actions', 'client_msg_id')
