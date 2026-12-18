"""invoice tally fields and company bank details

Revision ID: c8f2a4b17e30
Revises: b7e4c1a92d08
Create Date: 2026-12-18 09:21:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c8f2a4b17e30"
down_revision: Union[str, Sequence[str], None] = "b7e4c1a92d08"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("document_kind", sa.String(length=32), nullable=False, server_default="TAX_INVOICE"))
    op.add_column("invoices", sa.Column("eway_bill_no", sa.String(length=32), nullable=True))
    op.add_column("invoices", sa.Column("transporter_name", sa.String(length=120), nullable=True))
    op.add_column("invoices", sa.Column("packing_charge", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column("invoices", sa.Column("reverse_charge", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("invoices", sa.Column("show_balance", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("invoices", sa.Column("previous_balance_snapshot", sa.Numeric(12, 2), nullable=True))
    op.add_column("invoices", sa.Column("current_balance_snapshot", sa.Numeric(12, 2), nullable=True))
    op.add_column("invoices", sa.Column("irn", sa.String(length=128), nullable=True))
    op.add_column("invoices", sa.Column("payment_terms", sa.String(length=80), nullable=False, server_default=""))
    op.add_column("invoices", sa.Column("reference_text", sa.String(length=80), nullable=False, server_default=""))
    op.add_column("invoices", sa.Column("buyer_order_no", sa.String(length=40), nullable=False, server_default=""))
    op.add_column("invoice_lines", sa.Column("discount_percent", sa.Numeric(5, 2), nullable=False, server_default="0"))
    op.add_column("invoice_lines", sa.Column("box_count", sa.Integer(), nullable=True))
    op.add_column("invoice_lines", sa.Column("qty_per_box", sa.String(length=20), nullable=True))
    op.add_column("invoice_lines", sa.Column("bundle_note", sa.String(length=80), nullable=True))
    op.add_column("company_settings", sa.Column("phone", sa.String(length=20), nullable=False, server_default=""))
    op.add_column("company_settings", sa.Column("email", sa.String(length=255), nullable=False, server_default=""))
    op.add_column("company_settings", sa.Column("state_code", sa.String(length=2), nullable=False, server_default=""))
    op.add_column("company_settings", sa.Column("short_code", sa.String(length=16), nullable=False, server_default=""))
    op.add_column("company_settings", sa.Column("bank_name", sa.String(length=80), nullable=False, server_default=""))
    op.add_column("company_settings", sa.Column("bank_account", sa.String(length=32), nullable=False, server_default=""))
    op.add_column("company_settings", sa.Column("bank_branch_ifsc", sa.String(length=80), nullable=False, server_default=""))
    op.add_column("company_settings", sa.Column("jurisdiction_state", sa.String(length=80), nullable=False, server_default=""))
    op.add_column("company_settings", sa.Column("invoice_triplicate", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("company_settings", sa.Column("show_bank_on_nontax", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("company_settings", sa.Column("logo_url", sa.String(length=255), nullable=False, server_default=""))


def downgrade() -> None:
    for column in (
        "logo_url",
        "show_bank_on_nontax",
        "invoice_triplicate",
        "jurisdiction_state",
        "bank_branch_ifsc",
        "bank_account",
        "bank_name",
        "short_code",
        "state_code",
        "email",
        "phone",
    ):
        op.drop_column("company_settings", column)
    for column in ("bundle_note", "qty_per_box", "box_count", "discount_percent"):
        op.drop_column("invoice_lines", column)
    for column in (
        "buyer_order_no",
        "reference_text",
        "payment_terms",
        "irn",
        "current_balance_snapshot",
        "previous_balance_snapshot",
        "show_balance",
        "reverse_charge",
        "packing_charge",
        "transporter_name",
        "eway_bill_no",
        "document_kind",
    ):
        op.drop_column("invoices", column)
