from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, Text
from sqlmodel import Field

from app.db.base import Entity


class WhatsAppMessageLog(Entity, table=True):
    __tablename__ = "whatsapp_message_logs"

    invoice_id: UUID | None = Field(
        default=None,
        foreign_key="invoices.id",
        nullable=True,
        index=True,
        ondelete="SET NULL",
    )
    customer_id: UUID = Field(
        foreign_key="customers.id", nullable=False, index=True, ondelete="RESTRICT"
    )
    recipient_phone: str = Field(max_length=20, nullable=False)
    doc_type: str = Field(max_length=40, nullable=False)
    template_name: str = Field(max_length=128, nullable=False)
    meta_media_id: str | None = Field(default=None, max_length=128, nullable=True)
    meta_wamid: str | None = Field(default=None, max_length=128, nullable=True, index=True)
    status: str = Field(max_length=16, nullable=False, index=True)
    error_code: str | None = Field(default=None, max_length=64, nullable=True)
    error_detail: str | None = Field(default=None, sa_type=Text, nullable=True)
    sent_by_user_id: UUID | None = Field(
        default=None, foreign_key="users.id", nullable=True, ondelete="SET NULL"
    )
    sent_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), nullable=True
    )
