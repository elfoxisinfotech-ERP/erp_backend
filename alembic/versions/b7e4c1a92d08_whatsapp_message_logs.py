"""whatsapp message logs and customer opt-in

Revision ID: b7e4c1a92d08
Revises: c1d4e8a73b20
Create Date: 2026-12-18 09:10:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b7e4c1a92d08"
down_revision: Union[str, Sequence[str], None] = "c1d4e8a73b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "customers",
        sa.Column("whatsapp_opt_in", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "customers",
        sa.Column("whatsapp_opt_in_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "whatsapp_message_logs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("invoice_id", sa.Uuid(), nullable=True),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_phone", sa.String(length=20), nullable=False),
        sa.Column("doc_type", sa.String(length=40), nullable=False),
        sa.Column("template_name", sa.String(length=128), nullable=False),
        sa.Column("meta_media_id", sa.String(length=128), nullable=True),
        sa.Column("meta_wamid", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("sent_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["sent_by_user_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_whatsapp_message_logs_invoice_id", "whatsapp_message_logs", ["invoice_id"])
    op.create_index("ix_whatsapp_message_logs_customer_id", "whatsapp_message_logs", ["customer_id"])
    op.create_index("ix_whatsapp_message_logs_status", "whatsapp_message_logs", ["status"])
    op.create_index(
        "ix_whatsapp_message_logs_meta_wamid",
        "whatsapp_message_logs",
        ["meta_wamid"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_whatsapp_message_logs_meta_wamid", table_name="whatsapp_message_logs")
    op.drop_index("ix_whatsapp_message_logs_status", table_name="whatsapp_message_logs")
    op.drop_index("ix_whatsapp_message_logs_customer_id", table_name="whatsapp_message_logs")
    op.drop_index("ix_whatsapp_message_logs_invoice_id", table_name="whatsapp_message_logs")
    op.drop_table("whatsapp_message_logs")
    op.drop_column("customers", "whatsapp_opt_in_at")
    op.drop_column("customers", "whatsapp_opt_in")
