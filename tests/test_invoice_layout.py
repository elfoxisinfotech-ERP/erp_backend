from decimal import Decimal

from weasyprint import HTML

from app.api.routes.invoice.invoice_html import (
    copy_labels,
    hsn_groups,
    output_tax_rows,
    packing_subline,
    render_invoice_html,
)
from app.api.routes.invoice.invoice_pdf import Bill, BillLine, inr, rupees_in_words


def test_indian_words() -> None:
    assert rupees_in_words(Decimal("45856")) == "INR Forty Five Thousand Eight Hundred Fifty Six Only"
    assert rupees_in_words(Decimal("66990")) == "INR Sixty Six Thousand Nine Hundred Ninety Only"
    assert rupees_in_words(Decimal("3190")) == "INR Three Thousand One Hundred Ninety Only"
    assert rupees_in_words(Decimal("797916")) == "INR Seven Lakh Ninety Seven Thousand Nine Hundred Sixteen Only"


def test_indian_commas() -> None:
    assert inr(Decimal("109507"), "₹") == "₹ 1,09,507.00"


def test_packing_subline() -> None:
    assert packing_subline(40, "28Dz", "") == "40Box*28Dz"
    assert packing_subline(None, None, "2 Bundal") == "2 Bundal"
    assert packing_subline(None, None, "1Mix Bundal") == "1Mix Bundal"
    assert packing_subline(None, None, "Total 2 Bundal") == "Total 2 Bundal"


def test_tax_rows_switch_on_state() -> None:
    lines = [_line(Decimal("1000"), Decimal("18"))]
    assert output_tax_rows(lines, same_state=False) == [("IGST OUTPUT @ 18%", Decimal("180.00"))]
    intra = output_tax_rows(lines, same_state=True)
    assert intra[0][0].startswith("CGST OUTPUT @ 9%")
    assert intra[1][0].startswith("SGST OUTPUT @ 9%")
    assert intra[0][1] + intra[1][1] == Decimal("180.00")


def test_hsn_groups_by_code_and_rate() -> None:
    lines = [
        _line(Decimal("100"), Decimal("18"), hsn="7208"),
        _line(Decimal("50"), Decimal("18"), hsn="7208"),
        _line(Decimal("20"), Decimal("5"), hsn="7208"),
    ]
    groups = hsn_groups(lines, same_state=False)
    assert len(groups) == 2
    assert groups[0]["taxable"] == Decimal("20.00")
    assert groups[1]["hsn"] == "7208"
    assert groups[1]["taxable"] == Decimal("150.00")
    assert groups[1]["igst"] == Decimal("27.00")


def test_copy_counts() -> None:
    assert copy_labels("TAX_INVOICE") == ["ORIGINAL FOR RECIPIENT", "DUPLICATE FOR TRANSPORTER"]
    assert copy_labels("TAX_INVOICE", triplicate=True)[-1] == "TRIPLICATE FOR SUPPLIER"
    assert copy_labels("BILL_OF_SUPPLY", copies=1) == ["Original"]


def test_sample_pdfs_stay_on_their_pages() -> None:
    tax = _bill("TAX_INVOICE")
    tax_doc = HTML(string=render_invoice_html(tax)).render()
    assert len(tax_doc.pages) == 2
    assert tax_doc.write_pdf().startswith(b"%PDF")
    plain = _bill("BILL_OF_SUPPLY", copies=1)
    plain_doc = HTML(string=render_invoice_html(plain)).render()
    assert len(plain_doc.pages) == 1
    html = render_invoice_html(tax)
    assert "ORIGINAL FOR RECIPIENT" in html
    assert "IGST OUTPUT" in html or "CGST OUTPUT" in html
    assert "Current Balance" not in render_invoice_html(_bill("TAX_INVOICE", show_balance=False))
    supplied = render_invoice_html(plain)
    assert "BILL OF SUPPLY" in supplied
    assert "HSN/SAC" not in supplied
    assert "₹ 1,250.00" in supplied


def _line(amount: Decimal, rate: Decimal, hsn: str = "7208") -> BillLine:
    return BillLine(
        description="Sheet",
        quantity=Decimal("10"),
        rate=Decimal("100"),
        unit="Kg",
        gst_percent=rate,
        amount=amount,
        hsn=hsn,
    )


def _bill(kind: str, *, copies: int = 2, show_balance: bool = False) -> Bill:
    line = BillLine(
        description="Thali",
        quantity=Decimal("2"),
        rate=Decimal("625"),
        unit="Nos",
        gst_percent=Decimal("18") if kind == "TAX_INVOICE" else Decimal("0"),
        amount=Decimal("1250"),
        hsn="7323" if kind == "TAX_INVOICE" else "",
        box_count=2,
        qty_per_box="1Nos",
        bundle_note="",
    )
    return Bill(
        number="SDS-1",
        dated="18-Dec-26",
        buyer_name="Apex Steel",
        buyer_address="Bhosari",
        buyer_state="Maharashtra",
        buyer_gstin="27AAAAA0000A1Z5" if kind == "TAX_INVOICE" else "",
        buyer_phone="9876543210",
        order_ref="PO-1",
        notes="",
        lines=[line],
        taxable=Decimal("1250"),
        cgst=Decimal("0"),
        sgst=Decimal("0"),
        igst=Decimal("225") if kind == "TAX_INVOICE" else Decimal("0"),
        delivery=Decimal("0"),
        total=Decimal("1250") if kind != "TAX_INVOICE" else Decimal("1475"),
        same_state=False,
        previous_balance=Decimal("100"),
        current_balance=Decimal("1575"),
        seller_gstin="27BBBBB0000B1Z5",
        seller_address="Pune",
        seller_state="Maharashtra",
        document_kind=kind,
        copies=copies,
        seller_name="Sai Daya Steel",
        short_code="SDS",
        show_balance=show_balance,
        jurisdiction="Maharashtra",
    )
