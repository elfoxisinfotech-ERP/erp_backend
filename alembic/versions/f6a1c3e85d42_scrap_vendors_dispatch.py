"""scrap class, vendor supply type, tax mode, dispatch tab

Revision ID: f6a1c3e85d42
Revises: e5f9b2d84c31
Create Date: 2026-12-22 16:15:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f6a1c3e85d42"
down_revision: Union[str, Sequence[str], None] = "e5f9b2d84c31"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("raw_materials", sa.Column("scrap_source", sa.String(length=16), nullable=True))
    op.add_column("raw_materials", sa.Column("tax_handling_mode", sa.String(length=16), nullable=True))
    op.execute("UPDATE raw_materials SET item_class = 'SCRAP' WHERE item_class = 'OTHER'")
    op.add_column(
        "suppliers",
        sa.Column("vendor_supply_type", sa.String(length=16), nullable=False, server_default="RAW_MATERIAL"),
    )
    op.add_column(
        "suppliers",
        sa.Column("tax_handling_mode", sa.String(length=16), nullable=False, server_default="GST_ONLY"),
    )
    op.execute(
        """
        UPDATE suppliers
        SET vendor_supply_type = CASE supply_kind
          WHEN 'products' THEN 'PART'
          WHEN 'both' THEN 'BOTH'
          ELSE 'RAW_MATERIAL'
        END
        """
    )
    op.execute(
        """
        UPDATE users
        SET tab_permissions = tab_permissions || jsonb_build_object('dispatch', tab_permissions -> 'sales')
        WHERE tab_permissions IS NOT NULL
          AND tab_permissions ? 'sales'
          AND NOT (tab_permissions ? 'dispatch')
        """
    )
    op.execute(
        """
        UPDATE user_invites
        SET tab_permissions = tab_permissions || jsonb_build_object('dispatch', tab_permissions -> 'sales')
        WHERE tab_permissions IS NOT NULL
          AND tab_permissions ? 'sales'
          AND NOT (tab_permissions ? 'dispatch')
        """
    )
    op.execute(
        """
        UPDATE users
        SET tab_permissions = tab_permissions || jsonb_build_object(
          'sales', tab_permissions -> 'sales_dispatch',
          'dispatch', tab_permissions -> 'sales_dispatch'
        )
        WHERE tab_permissions IS NOT NULL
          AND tab_permissions ? 'sales_dispatch'
          AND NOT (tab_permissions ? 'sales')
        """
    )


def downgrade() -> None:
    op.drop_column("suppliers", "tax_handling_mode")
    op.drop_column("suppliers", "vendor_supply_type")
    op.drop_column("raw_materials", "tax_handling_mode")
    op.drop_column("raw_materials", "scrap_source")
