from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.api.routes.customer.customer_model import Customer
from app.api.routes.invoice.gst import money
from app.api.routes.invoice.invoice_model import Invoice, Payment
from app.api.routes.ledger.ledger import (
    InvoiceFact,
    OrderFact,
    PartyFact,
    ReceiptFact,
    SentFact,
    ledger_lines,
    order_is_gst,
)
from app.api.routes.purchase_order.purchase_order_model import (
    PurchaseOrder,
    PurchaseOrderLine,
    PurchasePayment,
)
from app.api.routes.sales.sales_model import SalesOrder
from app.api.routes.supplier.supplier_model import Supplier
from app.config import auth_settings


def _stamp(moment: datetime, zone: ZoneInfo) -> datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(zone)


def _day(moment: datetime, zone: ZoneInfo) -> date:
    return _stamp(moment, zone).date()


def _gst_number(value: str | None) -> str:
    return (value or "").strip()


class LedgerService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def read(
        self,
        *,
        book: str,
        duration: str,
        range_start: date | None,
        range_end: date | None,
        sort: str,
        today: date,
    ):
        zone = ZoneInfo(auth_settings.APP_TIMEZONE)
        parties = await self._parties()
        invoices, receipts = await self._sales(zone)
        orders, sent = await self._purchases(zone)
        return ledger_lines(
            parties,
            invoices,
            receipts,
            orders,
            sent,
            book=book,
            duration=duration,
            range_start=range_start,
            range_end=range_end,
            sort=sort,
            today=today,
        )

    async def _parties(self) -> list[PartyFact]:
        customers = list(await self.session.scalars(select(Customer)))
        suppliers = list(await self.session.scalars(select(Supplier)))
        rows = [
            PartyFact(
                party_id=str(row.id),
                kind="customer",
                name=row.name,
                gst_number=_gst_number(row.gst_number),
            )
            for row in customers
        ]
        rows.extend(
            PartyFact(
                party_id=str(row.id),
                kind="supplier",
                name=row.supplier_company_name,
                gst_number=_gst_number(row.gst_number),
            )
            for row in suppliers
        )
        return rows

    async def _sales(self, zone: ZoneInfo) -> tuple[list[InvoiceFact], list[ReceiptFact]]:
        invoice_rows = (
            await self.session.execute(
                select(
                    Invoice.customer_id,
                    Invoice.total_amount,
                    Invoice.amount_paid,
                    Invoice.created_at,
                    SalesOrder.gst_billing,
                ).join(SalesOrder, SalesOrder.id == Invoice.sales_order_id)
            )
        ).all()
        invoices = [
            InvoiceFact(
                customer_id=str(row.customer_id),
                total=money(row.total_amount),
                paid=money(row.amount_paid),
                opened_on=_day(row.created_at, zone),
                gst=bool(row.gst_billing),
            )
            for row in invoice_rows
        ]
        receipt_rows = (
            await self.session.execute(
                select(
                    Invoice.customer_id,
                    Payment.id.label("payment_id"),
                    Payment.amount,
                    Payment.created_at,
                    SalesOrder.gst_billing,
                )
                .join(Invoice, Invoice.id == Payment.invoice_id)
                .join(SalesOrder, SalesOrder.id == Invoice.sales_order_id)
            )
        ).all()
        receipts = [
            ReceiptFact(
                customer_id=str(row.customer_id),
                amount=money(row.amount),
                paid_on=_day(row.created_at, zone),
                gst=bool(row.gst_billing),
                transaction_id=str(row.payment_id),
                paid_at=_stamp(row.created_at, zone),
            )
            for row in receipt_rows
        ]
        return invoices, receipts

    async def _purchases(self, zone: ZoneInfo) -> tuple[list[OrderFact], list[SentFact]]:
        orders = list(await self.session.scalars(select(PurchaseOrder)))
        lines = list(await self.session.scalars(select(PurchaseOrderLine)))
        payments = list(await self.session.scalars(select(PurchasePayment)))
        grouped: dict[str, list[PurchaseOrderLine]] = {}
        for line in lines:
            grouped.setdefault(str(line.purchase_order_id), []).append(line)
        facts: list[OrderFact] = []
        meta: dict[str, tuple[str, bool, str]] = {}
        for order in orders:
            order_lines = grouped.get(str(order.id), [])
            total = money(
                sum((line.quantity * line.unit_price for line in order_lines), Decimal("0"))
            )
            gst = order_is_gst([line.gst for line in order_lines])
            order_id = str(order.id)
            facts.append(
                OrderFact(
                    supplier_id=str(order.supplier_id),
                    status=order.status,
                    total=total,
                    paid=money(order.amount_paid),
                    opened_on=_day(order.created_at, zone),
                    gst=gst,
                )
            )
            meta[order_id] = (str(order.supplier_id), gst, order.status)
        sent = []
        for payment in payments:
            found = meta.get(str(payment.purchase_order_id))
            if found is None:
                continue
            supplier_id, gst, status = found
            sent.append(
                SentFact(
                    supplier_id=supplier_id,
                    amount=money(payment.amount),
                    paid_on=_day(payment.created_at, zone),
                    gst=gst,
                    status=status,
                    transaction_id=str(payment.id),
                    paid_at=_stamp(payment.created_at, zone),
                )
            )
        return facts, sent
