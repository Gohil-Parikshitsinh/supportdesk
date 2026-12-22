"""messages idempotency index includes role

Revision ID: 60db2b481e0e
Revises: a75445504087
Create Date: 2026-12-22 05:40:05.940486

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '60db2b481e0e'
down_revision: Union[str, None] = 'a75445504087'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """A turn stores client_msg_id on *both* its user row and its
    assistant row (see app/services/conversations/service.py) -- letting
    a replayed POST /v1/chat/messages reconstruct TurnResult by finding
    the (conversation_id, client_msg_id, role='assistant') row directly,
    without a created_at-ordering guess. The original index from
    56783be3107f didn't include `role`, so it couldn't allow both rows to
    share one client_msg_id; this replaces it with one that does, while
    still rejecting a second row of the *same* role for the same
    (conversation_id, client_msg_id) -- the actual duplicate this guards
    against.
    """
    op.drop_index("uq_messages_conversation_client_msg_id", table_name="messages")
    op.create_index(
        "uq_messages_conversation_client_msg_id_role",
        "messages",
        ["tenant_id", "conversation_id", "client_msg_id", "role"],
        unique=True,
        postgresql_where=sa.text("client_msg_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_messages_conversation_client_msg_id_role", table_name="messages")
    op.create_index(
        "uq_messages_conversation_client_msg_id",
        "messages",
        ["tenant_id", "conversation_id", "client_msg_id"],
        unique=True,
        postgresql_where=sa.text("client_msg_id IS NOT NULL"),
    )
