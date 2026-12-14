"""material families and send weight

Revision ID: c1d4e8a73b20
Revises: a4d8e1c92b10
Create Date: 2026-12-13 09:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c1d4e8a73b20"
down_revision: Union[str, Sequence[str], None] = "a4d8e1c92b10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("raw_material_categories", sa.Column("parent_id", sa.Uuid(), nullable=True))
    op.create_index("ix_raw_material_categories_parent_id", "raw_material_categories", ["parent_id"])
    op.create_foreign_key(
        "fk_raw_material_categories_parent_id",
        "raw_material_categories",
        "raw_material_categories",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute("UPDATE raw_materials SET kind = 'other' WHERE kind IN ('polish', 'color')")
    op.execute(
        """
        INSERT INTO raw_material_categories (id, name, created_at, updated_at)
        SELECT gen_random_uuid(), seed.name, now(), now()
        FROM (VALUES ('Circle'), ('PL'), ('Pharma'), ('Bought parts')) AS seed(name)
        WHERE NOT EXISTS (
          SELECT 1 FROM raw_material_categories existing
          WHERE lower(existing.name) = lower(seed.name)
        )
        """
    )
    op.execute(
        """
        UPDATE raw_materials material
        SET category_id = category.id
        FROM raw_material_categories category
        WHERE material.kind = 'sheet'
          AND material.category_id IS NULL
          AND lower(category.name) = 'pharma'
        """
    )
    op.add_column("stage_sends", sa.Column("weight_kg", sa.Numeric(14, 3), nullable=True))
    op.add_column("stage_sends", sa.Column("returned_weight_kg", sa.Numeric(14, 3), nullable=True))
    op.execute(
        """
        UPDATE product_route_steps step
        SET allows_send_out = true
        FROM operations operation
        WHERE operation.id = step.operation_id
          AND lower(operation.name) = 'coloring'
        """
    )
    op.execute(
        """
        UPDATE production_job_stages stage
        SET allows_send_out = true
        FROM operations operation
        WHERE operation.id = stage.operation_id
          AND lower(operation.name) = 'coloring'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE production_job_stages stage
        SET allows_send_out = false
        FROM operations operation
        WHERE operation.id = stage.operation_id
          AND lower(operation.name) = 'coloring'
        """
    )
    op.execute(
        """
        UPDATE product_route_steps step
        SET allows_send_out = false
        FROM operations operation
        WHERE operation.id = step.operation_id
          AND lower(operation.name) = 'coloring'
        """
    )
    op.drop_column("stage_sends", "returned_weight_kg")
    op.drop_column("stage_sends", "weight_kg")
    op.drop_constraint("fk_raw_material_categories_parent_id", "raw_material_categories", type_="foreignkey")
    op.drop_index("ix_raw_material_categories_parent_id", table_name="raw_material_categories")
    op.drop_column("raw_material_categories", "parent_id")
