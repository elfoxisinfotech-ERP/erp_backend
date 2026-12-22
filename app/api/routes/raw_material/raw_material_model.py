from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import DateTime, Numeric, Text
from sqlmodel import Field

from app.db.base import Entity


class RawMaterialCategory(Entity, table=True):
    __tablename__ = "raw_material_categories"

    name: str = Field(max_length=150, unique=True, nullable=False, index=True)
    parent_id: UUID | None = Field(
        default=None,
        foreign_key="raw_material_categories.id",
        nullable=True,
        index=True,
        ondelete="SET NULL",
    )
    expires_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True), nullable=True)


class RawMaterial(Entity, table=True):
    __tablename__ = "raw_materials"

    name: str = Field(max_length=255, nullable=False, index=True)
    quantity: Decimal = Field(default=Decimal("0"), sa_type=Numeric(14, 3), nullable=False)
    alert_quantity: Decimal = Field(default=Decimal("0"), sa_type=Numeric(14, 3), nullable=False)
    measurement_unit_id: UUID = Field(
        foreign_key="measurement_units.id",
        nullable=False,
        index=True,
        ondelete="RESTRICT",
    )
    price: Decimal = Field(default=Decimal("0"), sa_type=Numeric(12, 2), nullable=False)
    purchase_price: Decimal = Field(default=Decimal("0"), sa_type=Numeric(12, 2), nullable=False)
    description: str | None = Field(default=None, sa_type=Text, nullable=True)
    kind: str = Field(default="sheet", max_length=32, nullable=False)
    stock_group: str = Field(default="core", max_length=16, nullable=False)
    responsible_user_id: UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
        index=True,
        ondelete="SET NULL",
    )
    category_id: UUID | None = Field(
        default=None,
        foreign_key="raw_material_categories.id",
        nullable=True,
        index=True,
        ondelete="RESTRICT",
    )
    supplier_id: UUID | None = Field(
        default=None,
        foreign_key="suppliers.id",
        nullable=True,
        index=True,
        ondelete="SET NULL",
    )
    thickness: str | None = Field(default=None, max_length=32, nullable=True)
    grade: str | None = Field(default=None, max_length=32, nullable=True)
    size: str | None = Field(default=None, max_length=64, nullable=True)
    parent_raw_material_id: UUID | None = Field(
        default=None,
        foreign_key="raw_materials.id",
        nullable=True,
        index=True,
        ondelete="SET NULL",
    )
    is_remnant: bool = Field(default=False, nullable=False)
    item_class: str = Field(default="RAW_MATERIAL", max_length=16, nullable=False, index=True)
    scrap_source: str | None = Field(default=None, max_length=16, nullable=True)
    tax_handling_mode: str | None = Field(default=None, max_length=16, nullable=True)
