from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class ItemHoldRead(BaseModel):
    quantity: Decimal
    department: str
    job_name: str
    job_id: UUID | None = None


class ItemMoveRead(BaseModel):
    at: datetime
    quantity: Decimal
    reason: str
    who: str
    note: str | None = None


class ItemPriceRead(BaseModel):
    at: datetime
    price: Decimal


class ItemBalanceRead(BaseModel):
    day: date
    quantity: Decimal


class ItemSupplierRead(BaseModel):
    name: str
    price: Decimal | None = None
    share: Decimal
    lead_days: Decimal | None = None
    received_share: Decimal
    failed_share: Decimal


class ItemOpenRead(BaseModel):
    at: datetime
    supplier: str
    quantity: Decimal


class ItemCustomerRead(BaseModel):
    name: str
    quantity: Decimal
    price: Decimal | None = None
    usual_price: Decimal | None = None


class ItemScrapRead(BaseModel):
    department: str
    scrap_qty: Decimal
    standard_percent: Decimal


class ItemEstimateRead(BaseModel):
    daily_use: Decimal | None = None
    days_of_supply: Decimal | None = None
    days_to_minimum: Decimal | None = None
    lead_days: Decimal | None = None
    buy_qty: Decimal | None = None
    note: str | None = None


class ItemRecordRead(BaseModel):
    id: UUID
    name: str
    unit: str
    category: str
    kind: str
    show_customers: bool
    show_output: bool
    on_hand: Decimal
    available: Decimal
    held: Decimal
    minimum: Decimal
    short_by: Decimal
    in_use: bool
    holds: list[ItemHoldRead]
    recent_use: Decimal
    prior_use: Decimal
    days_since_move: int | None = None
    days_at_zero: int
    estimate: ItemEstimateRead
    last_buy: Decimal | None = None
    average_buy: Decimal | None = None
    last_sell: Decimal | None = None
    usual_sell: Decimal | None = None
    stock_value: Decimal | None = None
    gst_spent: Decimal | None = None
    plain_spent: Decimal | None = None
    prices: list[ItemPriceRead]
    suppliers: list[ItemSupplierRead]
    open_orders: list[ItemOpenRead]
    received_count: int
    failed_count: int
    open_count: int
    customers: list[ItemCustomerRead]
    units_made: Decimal | None = None
    qty_in: Decimal
    qty_out: Decimal
    last_receipt: datetime | None = None
    last_issue: datetime | None = None
    balances: list[ItemBalanceRead]
    use_points: list[ItemBalanceRead]
    moves: list[ItemMoveRead]
    scrap: list[ItemScrapRead]
    worst_department: str | None = None
    good_pieces: Decimal | None = None
    pieces_started: Decimal | None = None
