"""department scrap percent

Revision ID: a4d8e1c92b10
Revises: b3c7e65a0d43
Create Date: 2026-12-11 14:10:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a4d8e1c92b10"
down_revision: Union[str, Sequence[str], None] = "b3c7e65a0d43"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "operations",
        sa.Column(
            "default_scrap_percent",
            sa.Numeric(6, 2),
            nullable=False,
            server_default="5",
        ),
    )


def downgrade() -> None:
    op.drop_column("operations", "default_scrap_percent")
