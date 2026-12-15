from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class SalesReport(BaseModel):
    total_orders: int
    pending_orders: int
    total_sales: Decimal | None = None
    gst_sales: Decimal | None = None
    non_gst_sales: Decimal | None = None


class ProductionReport(BaseModel):
    total_jobs: int
    completed_jobs: int
    jobs_in_progress: int
    pending_jobs: int


class LowStockItem(BaseModel):
    kind: str
    id: UUID
    name: str
    on_hand: Decimal
    minimum: Decimal
    product_type: str | None = None


class MachineDown(BaseModel):
    name: str
    operation_name: str


class DailyWork(BaseModel):
    jobs_in_progress: int = 0
    good_quantity: Decimal = Decimal("0")
    scrap_quantity: Decimal = Decimal("0")
    staff_count: int = 0
    products: list[str] = []
    staff: list[str] = []


class PurchaseTile(BaseModel):
    suppliers: int = 0
    places: list[str] = []
    spend: Decimal | None = None


class SalesTile(BaseModel):
    customers: int = 0
    places: list[str] = []
    profit: Decimal | None = None
    bundles: int = 0


class ReadyPiece(BaseModel):
    name: str
    on_hand: Decimal
    available: Decimal = Decimal("0")
    price: Decimal | None = None
    profit_each: Decimal | None = None


class IncomingShipment(BaseModel):
    supplier: str
    status: str
    amount: Decimal | None = None
    load: Decimal
    created_at: datetime


class MoneySide(BaseModel):
    count: int = 0
    amount: Decimal | None = None
    names: list[str] = []


class UnpaidSplit(BaseModel):
    gst: MoneySide = MoneySide()
    non_gst: MoneySide = MoneySide()


class SalesSplit(BaseModel):
    gst: Decimal | None = None
    non_gst: Decimal | None = None


class DashboardRead(BaseModel):
    role_name: str
    sales: SalesReport | None = None
    production: ProductionReport | None = None
    low_stock: int = 0
    low_stock_items: list[LowStockItem] = []
    approvals: int = 0
    unpaid_invoices: int = 0
    unpaid_amount: Decimal | None = None
    late_jobs: int = 0
    open_problems: int = 0
    machines_down: list[MachineDown] = []
    my_jobs: int = 0
    incoming_shipments: int = 0
    daily_work: DailyWork = DailyWork()
    purchase_tile: PurchaseTile = PurchaseTile()
    sales_tile: SalesTile = SalesTile()
    ready_stock: list[ReadyPiece] = []
    approval_names: list[str] = []
    incoming: list[IncomingShipment] = []
    unpaid_split: UnpaidSplit = UnpaidSplit()
    sales_split: SalesSplit = SalesSplit()


class DepartmentYield(BaseModel):
    name: str
    good: Decimal
    scrap: Decimal


class LateJob(BaseModel):
    id: UUID
    product_name: str | None = None
    due_at: datetime
    status: str
    current_operation_name: str | None = None


class ShopReport(BaseModel):
    yields: list[DepartmentYield]
    late_jobs: list[LateJob]
    unpaid_count: int
    unpaid_total: Decimal | None = None


class PlannerOrder(BaseModel):
    id: UUID
    label: str
    customer_name: str
    place: str
    created_at: datetime


class PlannerJob(BaseModel):
    id: UUID
    product_name: str | None = None
    department: str | None = None
    status: str
    due_at: datetime | None = None


class ScrapPerson(BaseModel):
    name: str
    good: Decimal = Decimal("0")
    scrap: Decimal = Decimal("0")


class DepartmentScrap(BaseModel):
    name: str
    percent: Decimal
    good: Decimal
    scrap: Decimal
    allowance: Decimal
    good_after: Decimal
    people: list[ScrapPerson] = []


class PlannerRead(BaseModel):
    orders: list[PlannerOrder]
    gst_sales: Decimal | None = None
    non_gst_sales: Decimal | None = None
    jobs: list[PlannerJob]
    raw_count: int = 0
    product_count: int = 0
    departments: list[DepartmentScrap]
    late_jobs: list[LateJob]
    unpaid_count: int = 0
    unpaid_total: Decimal | None = None
