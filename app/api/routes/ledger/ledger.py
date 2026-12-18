"""Payments ledger.

Credit is money received from a customer. Debit is money sent to a supplier.
Outstanding stays the live remainder, so a date range does not hide an old bill.
GST and non-GST are never added into one figure.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.api.routes.invoice.gst import money

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class PartyFact:
    party_id: str
    kind: str
    name: str
    gst_number: str


@dataclass(frozen=True)
class InvoiceFact:
    customer_id: str
    total: Decimal
    paid: Decimal
    opened_on: date
    gst: bool


@dataclass(frozen=True)
class ReceiptFact:
    customer_id: str
    amount: Decimal
    paid_on: date
    gst: bool
    transaction_id: str = ""
    paid_at: datetime | None = None


@dataclass(frozen=True)
class OrderFact:
    supplier_id: str
    status: str
    total: Decimal
    paid: Decimal
    opened_on: date
    gst: bool


@dataclass(frozen=True)
class SentFact:
    supplier_id: str
    amount: Decimal
    paid_on: date
    gst: bool
    status: str
    transaction_id: str = ""
    paid_at: datetime | None = None


@dataclass(frozen=True)
class LedgerLine:
    paid_on: date
    paid_at: datetime | None
    transaction_id: str
    party: str
    name: str
    gst_number: str
    side: str
    amount: Decimal
    outstanding: Decimal
    status: str


def duration_bounds(
    duration: str,
    today: date,
    range_start: date | None,
    range_end: date | None,
) -> tuple[date | None, date | None]:
    if duration == "all":
        return None, None
    if duration == "month":
        return today.replace(day=1), today
    if duration == "days7":
        return today - timedelta(days=6), today
    if duration == "days30":
        return today - timedelta(days=29), today
    if duration == "custom":
        if range_start is None or range_end is None:
            raise ValueError("Choose both dates")
        if range_start > range_end:
            raise ValueError("The start date is after the end date")
        return range_start, range_end
    raise ValueError("That duration is not recognised")


def _in_window(day: date, start: date | None, end: date | None) -> bool:
    if start is not None and day < start:
        return False
    if end is not None and day > end:
        return False
    return True


def order_is_gst(line_gst: list[bool]) -> bool:
    return any(line_gst)


def _due(total: Decimal, paid: Decimal) -> Decimal:
    owing = money(total - paid)
    if owing < 0:
        return ZERO
    return owing


def _order_open(order: OrderFact) -> bool:
    if order.status == "cancelled":
        return False
    if order.status == "draft" and money(order.paid) <= 0:
        return False
    return True


def _customer_outstanding(invoices: list[InvoiceFact], gst: bool) -> tuple[Decimal, date | None]:
    outstanding = ZERO
    oldest: date | None = None
    for bill in invoices:
        if bill.gst is not gst:
            continue
        owing = _due(bill.total, bill.paid)
        outstanding = money(outstanding + owing)
        if owing > 0 and (oldest is None or bill.opened_on < oldest):
            oldest = bill.opened_on
    return outstanding, oldest


def _supplier_outstanding(orders: list[OrderFact], gst: bool) -> tuple[Decimal, date | None]:
    outstanding = ZERO
    oldest: date | None = None
    for order in orders:
        if order.gst is not gst or not _order_open(order):
            continue
        owing = _due(order.total, order.paid)
        outstanding = money(outstanding + owing)
        if owing > 0 and (oldest is None or order.opened_on < oldest):
            oldest = order.opened_on
    return outstanding, oldest


def _entry(
    party: PartyFact,
    *,
    paid_on: date,
    paid_at: datetime | None,
    transaction_id: str,
    side: str,
    amount: Decimal,
    outstanding: Decimal,
) -> LedgerLine:
    return LedgerLine(
        paid_on=paid_on,
        paid_at=paid_at,
        transaction_id=transaction_id,
        party=party.kind,
        name=party.name,
        gst_number=party.gst_number,
        side=side,
        amount=money(amount),
        outstanding=outstanding,
        status="open" if outstanding > 0 else "settled",
    )


def _open_entry(party: PartyFact, oldest: date | None, outstanding: Decimal) -> list[LedgerLine]:
    if outstanding <= 0 or oldest is None:
        return []
    return [
        _entry(
            party,
            paid_on=oldest,
            paid_at=None,
            transaction_id="",
            side="open",
            amount=ZERO,
            outstanding=outstanding,
        )
    ]


def _customer_entries(
    party: PartyFact,
    invoices: list[InvoiceFact],
    receipts: list[ReceiptFact],
    *,
    gst: bool,
    start: date | None,
    end: date | None,
) -> list[LedgerLine]:
    outstanding, oldest = _customer_outstanding(invoices, gst)
    rows = [
        _entry(
            party,
            paid_on=receipt.paid_on,
            paid_at=receipt.paid_at,
            transaction_id=receipt.transaction_id,
            side="credit",
            amount=receipt.amount,
            outstanding=outstanding,
        )
        for receipt in receipts
        if receipt.gst is gst and _in_window(receipt.paid_on, start, end)
    ]
    if rows:
        return rows
    return _open_entry(party, oldest, outstanding)


def _supplier_entries(
    party: PartyFact,
    orders: list[OrderFact],
    sent: list[SentFact],
    *,
    gst: bool,
    start: date | None,
    end: date | None,
) -> list[LedgerLine]:
    outstanding, oldest = _supplier_outstanding(orders, gst)
    rows = [
        _entry(
            party,
            paid_on=payment.paid_on,
            paid_at=payment.paid_at,
            transaction_id=payment.transaction_id,
            side="debit",
            amount=payment.amount,
            outstanding=outstanding,
        )
        for payment in sent
        if payment.gst is gst and payment.status != "cancelled" and _in_window(payment.paid_on, start, end)
    ]
    if rows:
        return rows
    return _open_entry(party, oldest, outstanding)


def _by_party(rows: list, attr: str) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for row in rows:
        grouped.setdefault(getattr(row, attr), []).append(row)
    return grouped


def _ordered(lines: list[LedgerLine], sort: str) -> list[LedgerLine]:
    if sort == "date":
        return sorted(lines, key=lambda row: (row.paid_on, row.transaction_id), reverse=True)
    if sort == "name":
        return sorted(lines, key=lambda row: (row.name.casefold(), row.paid_on))
    if sort == "outstanding":
        return sorted(lines, key=lambda row: (-row.outstanding, row.name.casefold(), row.paid_on))
    if sort == "oldest":
        return sorted(lines, key=lambda row: (row.paid_on, row.name.casefold()))
    raise ValueError("That sort is not recognised")


def ledger_lines(
    parties: list[PartyFact],
    invoices: list[InvoiceFact],
    receipts: list[ReceiptFact],
    orders: list[OrderFact],
    sent: list[SentFact],
    *,
    book: str,
    duration: str,
    range_start: date | None,
    range_end: date | None,
    sort: str,
    today: date,
) -> list[LedgerLine]:
    if book not in {"gst", "non_gst"}:
        raise ValueError("That book is not recognised")
    start, end = duration_bounds(duration, today, range_start, range_end)
    gst = book == "gst"
    bills = _by_party(invoices, "customer_id")
    taken = _by_party(receipts, "customer_id")
    placed = _by_party(orders, "supplier_id")
    paid_out = _by_party(sent, "supplier_id")
    lines: list[LedgerLine] = []
    for party in parties:
        if party.kind == "customer":
            lines.extend(
                _customer_entries(
                    party,
                    bills.get(party.party_id, []),
                    taken.get(party.party_id, []),
                    gst=gst,
                    start=start,
                    end=end,
                )
            )
        elif party.kind == "supplier":
            lines.extend(
                _supplier_entries(
                    party,
                    placed.get(party.party_id, []),
                    paid_out.get(party.party_id, []),
                    gst=gst,
                    start=start,
                    end=end,
                )
            )
    return _ordered(lines, sort)
