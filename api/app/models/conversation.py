import enum

from sqlalchemy import Enum, ForeignKeyConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantOwnedMixin


class ConversationStatus(str, enum.Enum):
    bot = "bot"
    handoff = "handoff"
    closed = "closed"


conversation_status_enum = Enum(
    ConversationStatus, name="conversation_status", native_enum=True
)


class Conversation(TenantOwnedMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_conversations_tenant_id"),
    )

    channel: Mapped[str] = mapped_column(nullable=False)
    status: Mapped[ConversationStatus] = mapped_column(
        conversation_status_enum, nullable=False, server_default=ConversationStatus.bot.value
    )
    customer_ref: Mapped[str | None] = mapped_column()
