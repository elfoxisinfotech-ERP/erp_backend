"""pending tab access notice

Revision ID: e5f9b2d84c31
Revises: d4e8a1c73b20
Create Date: 2026-12-21 13:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "e5f9b2d84c31"
down_revision: Union[str, Sequence[str], None] = "d4e8a1c73b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("access_notice", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "access_notice")
