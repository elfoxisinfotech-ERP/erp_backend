from datetime import date
from decimal import Decimal

from app.api.routes.ledger.ledger import (
    InvoiceFact,
    OrderFact,
    PartyFact,
    ReceiptFact,
    SentFact,
    ledger_lines,
    order_is_gst,
)
from app.api.routes.ledger.ledger_schemas import LedgerRowRead

TODAY = date(2026, 12, 18)


def _lines(**kwargs):
    defaults = {
        "book": "gst",
        "duration": "all",
        "range_start": None,
        "range_end": None,
        "sort": "date",
        "today": TODAY,
    }
    defaults.update(kwargs)
    return ledger_lines(
        defaults.pop("parties"),
        defaults.pop("invoices"),
        defaults.pop("receipts"),
        defaults.pop("orders"),
        defaults.pop("sent"),
        **defaults,
    )


def test_customer_receipt_leaves_the_rest_to_receive() -> None:
    rows = _lines(
        parties=[PartyFact("c1", "customer", "Kaveri Stores", "24AAAAA0000A1Z5")],
        invoices=[InvoiceFact("c1", Decimal("1000"), Decimal("400"), date(2026, 11, 1), True)],
        receipts=[ReceiptFact("c1", Decimal("400"), date(2026, 11, 2), True, "pay-45856")],
        orders=[],
        sent=[],
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.paid_on == date(2026, 11, 2)
    assert row.transaction_id == "pay-45856"
    assert row.side == "credit"
    assert row.amount == Decimal("400.00")
    assert row.outstanding == Decimal("600.00")
    assert row.status == "open"


def test_supplier_payment_leaves_the_rest_to_give() -> None:
    rows = _lines(
        parties=[PartyFact("s1", "supplier", "Sheet Co", "27BBBBB0000B1Z5")],
        invoices=[],
        receipts=[],
        orders=[OrderFact("s1", "accounted", Decimal("500"), Decimal("100"), date(2026, 12, 1), True)],
        sent=[SentFact("s1", Decimal("100"), date(2026, 12, 2), True, "accounted", "pay-66990")],
    )
    row = rows[0]
    assert row.paid_on == date(2026, 12, 2)
    assert row.transaction_id == "pay-66990"
    assert row.side == "debit"
    assert row.amount == Decimal("100.00")
    assert row.outstanding == Decimal("400.00")
    assert row.status == "open"


def test_duration_hides_an_old_receipt_and_keeps_outstanding() -> None:
    rows = _lines(
        parties=[PartyFact("c1", "customer", "Kaveri Stores", "")],
        invoices=[InvoiceFact("c1", Decimal("1000"), Decimal("400"), date(2026, 11, 1), True)],
        receipts=[ReceiptFact("c1", Decimal("400"), date(2026, 11, 2), True)],
        orders=[],
        sent=[],
        duration="month",
    )
    assert rows[0].side == "open"
    assert rows[0].transaction_id == ""
    assert rows[0].paid_on == date(2026, 11, 1)
    assert rows[0].outstanding == Decimal("600.00")


def test_non_gst_invoice_stays_out_of_the_gst_book() -> None:
    parties = [PartyFact("c1", "customer", "Kaveri Stores", "")]
    invoices = [InvoiceFact("c1", Decimal("100"), Decimal("0"), date(2026, 12, 1), False)]
    assert _lines(parties=parties, invoices=invoices, receipts=[], orders=[], sent=[]) == []
    other = _lines(
        parties=parties,
        invoices=invoices,
        receipts=[],
        orders=[],
        sent=[],
        book="non_gst",
    )
    assert other[0].side == "open"
    assert other[0].outstanding == Decimal("100.00")
    assert other[0].amount == Decimal("0.00")


def test_cancelled_order_is_left_out() -> None:
    rows = _lines(
        parties=[PartyFact("s1", "supplier", "Sheet Co", "")],
        invoices=[],
        receipts=[],
        orders=[OrderFact("s1", "cancelled", Decimal("500"), Decimal("100"), date(2026, 12, 1), True)],
        sent=[SentFact("s1", Decimal("100"), date(2026, 12, 2), True, "cancelled")],
    )
    assert rows == []


def test_draft_without_a_payment_is_left_out() -> None:
    rows = _lines(
        parties=[PartyFact("s1", "supplier", "Sheet Co", "")],
        invoices=[],
        receipts=[],
        orders=[OrderFact("s1", "draft", Decimal("200"), Decimal("0"), date(2026, 12, 1), True)],
        sent=[],
    )
    assert rows == []


def test_one_gst_line_puts_the_order_in_the_gst_book() -> None:
    assert order_is_gst([False, True]) is True
    assert order_is_gst([False, False]) is False
    assert order_is_gst([]) is False


def test_ledger_row_has_no_current_balance() -> None:
    assert "transaction_id" in LedgerRowRead.model_fields
    assert "paid_on" in LedgerRowRead.model_fields
    assert "current_balance" not in LedgerRowRead.model_fields
    assert "current_balance_snapshot" not in LedgerRowRead.model_fields
