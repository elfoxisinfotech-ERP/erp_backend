"""tab permissions and material item class

Revision ID: d4e8a1c73b20
Revises: c8f2a4b17e30
Create Date: 2026-12-21 12:10:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "d4e8a1c73b20"
down_revision: Union[str, Sequence[str], None] = "c8f2a4b17e30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("tab_permissions", JSONB(), nullable=True))
    op.add_column("user_invites", sa.Column("tab_permissions", JSONB(), nullable=True))
    op.add_column(
        "raw_materials",
        sa.Column("item_class", sa.String(length=16), nullable=False, server_default="RAW_MATERIAL"),
    )
    op.create_index("ix_raw_materials_item_class", "raw_materials", ["item_class"])
    op.execute(
        """
        WITH RECURSIVE bought AS (
          SELECT id FROM raw_material_categories WHERE lower(name) = 'bought parts'
          UNION ALL
          SELECT child.id
          FROM raw_material_categories child
          JOIN bought parent ON child.parent_id = parent.id
        )
        UPDATE raw_materials
        SET item_class = 'PART'
        WHERE category_id IN (SELECT id FROM bought)
        """
    )


def downgrade() -> None:
    op.drop_index("ix_raw_materials_item_class", table_name="raw_materials")
    op.drop_column("raw_materials", "item_class")
    op.drop_column("user_invites", "tab_permissions")
    op.drop_column("users", "tab_permissions")
