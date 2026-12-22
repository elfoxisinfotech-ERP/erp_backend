from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RawMaterialCategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    parent_id: UUID | None = None


class RawMaterialCategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    parent_id: UUID | None = None


class RawMaterialCategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    parent_id: UUID | None = None
    expires_at: datetime | None = None


class BoughtPartCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class ReplaceRequest(BaseModel):
    replacement_id: UUID | None = None
    temporary_name: str | None = Field(default=None, min_length=1, max_length=150)

    @model_validator(mode="after")
    def one_choice(self):
        has_existing = self.replacement_id is not None
        has_temporary = bool(self.temporary_name and self.temporary_name.strip())
        if has_existing == has_temporary:
            raise ValueError("Choose an existing item or a temporary name")
        return self


class RawMaterialCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    quantity: Decimal = Field(default=Decimal("0"), ge=0)
    alert_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    measurement_unit_id: UUID
    price: Decimal = Field(default=Decimal("0"), ge=0)
    purchase_price: Decimal = Field(default=Decimal("0"), ge=0)
    description: str | None = None
    kind: str = "sheet"
    stock_group: str = "core"
    responsible_user_id: UUID | None = None
    category_id: UUID | None = None
    supplier_id: UUID | None = None
    thickness: str | None = Field(default=None, max_length=32)
    grade: str | None = Field(default=None, max_length=32)
    size: str | None = Field(default=None, max_length=64)
    item_class: str = "RAW_MATERIAL"
    scrap_source: str | None = Field(default=None, max_length=16)
    tax_handling_mode: str | None = Field(default=None, max_length=16)
    parent_raw_material_id: UUID | None = None


class RawMaterialUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    quantity: Decimal | None = Field(default=None, ge=0)
    alert_quantity: Decimal | None = Field(default=None, ge=0)
    measurement_unit_id: UUID | None = None
    price: Decimal | None = Field(default=None, ge=0)
    purchase_price: Decimal | None = Field(default=None, ge=0)
    description: str | None = None
    kind: str | None = None
    stock_group: str | None = None
    responsible_user_id: UUID | None = None
    category_id: UUID | None = None
    supplier_id: UUID | None = None
    thickness: str | None = Field(default=None, max_length=32)
    grade: str | None = Field(default=None, max_length=32)
    size: str | None = Field(default=None, max_length=64)
    item_class: str | None = None
    scrap_source: str | None = Field(default=None, max_length=16)
    tax_handling_mode: str | None = Field(default=None, max_length=16)
    parent_raw_material_id: UUID | None = None


class RawMaterialRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    quantity: Decimal
    alert_quantity: Decimal
    measurement_unit_id: UUID
    price: Decimal | None = None
    purchase_price: Decimal | None = None
    description: str | None = None
    kind: str = "sheet"
    stock_group: str = "core"
    responsible_user_id: UUID | None = None
    category_id: UUID | None = None
    supplier_id: UUID | None = None
    thickness: str | None = None
    grade: str | None = None
    size: str | None = None
    parent_raw_material_id: UUID | None = None
    is_remnant: bool = False
    item_class: str = "RAW_MATERIAL"
    scrap_source: str | None = None
    tax_handling_mode: str | None = None
    on_hand: Decimal | None = None
    held: Decimal | None = None
    available: Decimal | None = None
    stock_status: str | None = None


class RawMaterialOption(BaseModel):
    id: UUID
    name: str
    kind: str
    stock_group: str = "core"
    item_class: str = "RAW_MATERIAL"


class MaterialLedgerItem(BaseModel):
    id: UUID
    name: str
    item_class: str
    category: str
    unit: str


class MaterialLedgerLocation(BaseModel):
    location_name: str
    quantity: Decimal


class MaterialLedgerEntry(BaseModel):
    date: datetime
    source_type: str
    reference_no: str
    reference_id: UUID | None = None
    location_name: str
    qty_in: Decimal
    qty_out: Decimal
    notes: str | None = None


class MaterialLedgerRead(BaseModel):
    item: MaterialLedgerItem
    total_stock: Decimal
    stock_by_location: list[MaterialLedgerLocation]
    entries: list[MaterialLedgerEntry]
    total_entries: int


class MaterialHoldRead(BaseModel):
    quantity: Decimal
    department: str
    job_name: str
    job_id: UUID | None = None


class MaterialMoveRead(BaseModel):
    at: datetime
    quantity: Decimal
    reason: str
    who: str
    note: str | None = None


class MaterialBuyRead(BaseModel):
    at: datetime
    supplier: str
    quantity: Decimal
    amount: Decimal | None = None


class MaterialMetricsRead(BaseModel):
    id: UUID
    name: str
    on_hand: Decimal
    available: Decimal
    held: Decimal
    minimum: Decimal
    short_by: Decimal
    in_use: bool
    purchase_price: Decimal | None = None
    stock_value: Decimal | None = None
    spent: Decimal | None = None
    holds: list[MaterialHoldRead]
    moves: list[MaterialMoveRead]
    purchases: list[MaterialBuyRead]
