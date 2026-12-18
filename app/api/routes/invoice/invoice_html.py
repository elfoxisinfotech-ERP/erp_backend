"""Tally-style invoice HTML. GST and non-tax documents do not share a layout."""

from decimal import Decimal
from html import escape

from app.api.routes.invoice.gst import money, split_gst

TAX_KIND = "TAX_INVOICE"
NON_TAX_KINDS = ("ESTIMATE", "PROFORMA", "DELIVERY_CHALLAN", "BILL_OF_SUPPLY")
_TITLES = {
    "TAX_INVOICE": "Tax Invoice",
    "ESTIMATE": "ESTIMATE",
    "PROFORMA": "PROFORMA INVOICE",
    "DELIVERY_CHALLAN": "DELIVERY CHALLAN",
    "BILL_OF_SUPPLY": "BILL OF SUPPLY",
}
_TAX_COPIES = (
    "ORIGINAL FOR RECIPIENT",
    "DUPLICATE FOR TRANSPORTER",
    "TRIPLICATE FOR SUPPLIER",
)
_PLAIN_COPIES = ("Original", "Duplicate")

BILL_CSS = """
@page { size: A4 portrait; margin: 8mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #000; font-family: "DejaVu Sans", sans-serif; font-size: 8.5pt; }
.sheet { break-after: page; }
.sheet:last-child { break-after: auto; }
.frame { border: 1px solid #000; }
table { width: 100%; border-collapse: collapse; }
th, td { border: 1px solid #000; padding: 2px 4px; vertical-align: top; }
th { font-weight: 700; text-align: center; font-size: 8pt; }
.right { text-align: right; }
.center { text-align: center; }
.seller { font-weight: 700; font-size: 12pt; }
.copy { text-align: right; font-weight: 700; font-size: 8pt; }
.sub { display: block; font-style: italic; font-size: 7.5pt; }
.meta td { width: 50%; }
.spacer td { height: 42mm; border-top: 0; }
.words { width: 70%; }
.sign { height: 18mm; }
.muted { font-size: 7.5pt; }
.badge { font-weight: 700; }
"""


def document_title(kind: str) -> str:
    return _TITLES.get(kind, "BILL OF SUPPLY")


def copy_labels(kind: str, *, copies: int = 2, triplicate: bool = False) -> list[str]:
    if kind == TAX_KIND:
        count = 3 if triplicate else 2
        return list(_TAX_COPIES[:count])
    count = 1 if copies == 1 else 2
    return list(_PLAIN_COPIES[:count])


def packing_subline(
    box_count: int | None,
    qty_per_box: str | None,
    bundle_note: str | None,
) -> str:
    parts: list[str] = []
    per_box = (qty_per_box or "").strip()
    if box_count and per_box:
        parts.append(f"{box_count}Box*{per_box}")
    elif box_count:
        parts.append(f"{box_count}Box")
    note = (bundle_note or "").strip()
    if note:
        parts.append(note)
    return " ".join(parts)


def output_tax_rows(lines, *, same_state: bool) -> list[tuple[str, Decimal]]:
    grouped: dict[Decimal, Decimal] = {}
    for line in lines:
        rate = money(line.gst_percent)
        if rate == 0:
            continue
        grouped[rate] = money(grouped.get(rate, money(0)) + line.amount)
    rows: list[tuple[str, Decimal]] = []
    for rate in sorted(grouped):
        taxable = grouped[rate]
        cgst, sgst, igst = split_gst(rate, taxable, same_state=same_state)
        if same_state:
            half = money(rate / 2)
            rows.append((f"CGST OUTPUT @ { _rate(half) }%", cgst))
            rows.append((f"SGST OUTPUT @ { _rate(half) }%", sgst))
        else:
            rows.append((f"IGST OUTPUT @ { _rate(rate) }%", igst))
    return rows


def hsn_groups(lines, *, same_state: bool) -> list[dict]:
    grouped: dict[tuple[str, Decimal], Decimal] = {}
    for line in lines:
        key = ((line.hsn or "").strip(), money(line.gst_percent))
        grouped[key] = money(grouped.get(key, money(0)) + line.amount)
    rows: list[dict] = []
    for (hsn, rate), taxable in sorted(grouped.items()):
        cgst, sgst, igst = split_gst(rate, taxable, same_state=same_state)
        rows.append(
            {
                "hsn": hsn or "—",
                "rate": rate,
                "taxable": taxable,
                "cgst": cgst,
                "sgst": sgst,
                "igst": igst,
                "cgst_rate": money(rate / 2) if same_state else money(0),
                "sgst_rate": money(rate / 2) if same_state else money(0),
                "igst_rate": rate if not same_state else money(0),
                "total_tax": money(cgst + sgst + igst),
            }
        )
    return rows


def render_invoice_html(bill) -> str:
    kind = bill.document_kind if bill.document_kind in _TITLES else (
        TAX_KIND if bill.lines and any(money(line.gst_percent) > 0 for line in bill.lines) else "BILL_OF_SUPPLY"
    )
    labels = copy_labels(kind, copies=bill.copies, triplicate=bill.include_triplicate)
    sheets = "".join(_sheet(bill, kind, label) for label in labels)
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{BILL_CSS}</style></head><body>{sheets}</body></html>"


def _sheet(bill, kind: str, label: str) -> str:
    tax = kind == TAX_KIND
    seller = _seller(bill, tax)
    buyer = _buyer(bill, tax)
    meta = _meta(bill, tax)
    items = _items(bill, tax)
    words = _words(bill)
    summary = _hsn(bill) if tax else ""
    footer = _footer(bill, tax)
    return (
        f"<article class='sheet'><div class='frame'>{seller}"
        f"<table><tr><td style='width:58%'>{buyer}</td><td class='copy'>{escape(label)}{meta}</td></tr></table>"
        f"{items}{words}{summary}{footer}</div></article>"
    )


def _seller(bill, tax: bool) -> str:
    if not tax:
        name = bill.short_code or bill.seller_name or "Seller"
        return f"<p class='seller center'>{escape(name)}</p><p class='center'>{escape(document_title('BILL_OF_SUPPLY' if bill.document_kind not in NON_TAX_KINDS else bill.document_kind))}</p>"
    title = document_title(TAX_KIND)
    logo = f"<img src='{escape(bill.logo_src)}' alt='' style='height:42px'/>" if bill.logo_src else ""
    state = _state_line(bill.seller_state, bill.seller_state_code)
    lines = [
        f"<p class='center muted'>{escape(title)}</p>",
        logo,
        f"<p class='seller center'>{escape(bill.seller_name or 'Seller')}</p>",
        f"<p class='center'>{escape(bill.seller_address)}</p>" if bill.seller_address else "",
        f"<p class='center'>GSTIN/UIN: {escape(bill.seller_gstin or '—')}</p>",
        f"<p class='center'>State Name: {escape(state)}</p>" if state else "",
        f"<p class='center'>{escape(' · '.join(part for part in (bill.seller_phone, bill.seller_email) if part))}</p>",
    ]
    return "".join(part for part in lines if part)


def _buyer(bill, tax: bool) -> str:
    if not tax:
        place = bill.buyer_state or bill.buyer_address
        transport = bill.transporter_name or bill.terms_of_delivery or "—"
        return (
            f"<p><b>{escape(bill.buyer_name)}</b></p>"
            f"<p>{escape(place)}</p>"
            f"<p>Transport: {escape(transport)}</p>"
        )
    state = _state_line(bill.buyer_state, bill.buyer_state_code)
    charge = ""
    if bill.reverse_charge is not None:
        charge = f"<p class='badge'>Reverse Charge: {'Yes' if bill.reverse_charge else 'No'}</p>"
    irn = f"<p>IRN: {escape(bill.irn)}</p>" if bill.irn else ""
    return (
        "<p class='muted'>Buyer (Bill to)</p>"
        f"<p><b>{escape(bill.buyer_name)}</b></p>"
        f"<p>{escape(bill.buyer_address)}</p>"
        f"<p>GSTIN/UIN: {escape(bill.buyer_gstin or '—')}</p>"
        f"<p>State Name: {escape(state or '—')}</p>"
        f"{charge}{irn}"
    )


def _meta(bill, tax: bool) -> str:
    rows = [
        ("Invoice No.", bill.number),
        ("Dated", bill.dated),
        ("Mode/Terms of Payment", bill.payment_terms),
        ("Reference No. & Date.", bill.reference),
        ("Other References", bill.other_references or bill.notes),
        ("Buyer's Order No.", bill.buyer_order_no or bill.order_ref),
        ("Dated", bill.buyer_order_date),
        ("Terms of Delivery", bill.terms_of_delivery or bill.transporter_name),
    ]
    if tax:
        rows.insert(1, ("e-Way Bill No.", bill.eway_bill_no))
    body = "".join(
        f"<tr><td>{escape(name)}</td><td><b>{escape(value or '')}</b></td></tr>" for name, value in rows
    )
    return f"<table class='meta'>{body}</table>"


def _items(bill, tax: bool) -> str:
    if tax:
        head = "<tr><th>Sl No.</th><th>Description of Goods</th><th>HSN/SAC</th><th>Quantity</th><th>Rate</th><th>per</th><th>Disc. %</th><th>Amount</th></tr>"
    else:
        head = "<tr><th>Sl No.</th><th>Description of Goods</th><th>Quantity</th><th>Rate</th><th>per</th><th>Disc. %</th><th>Amount</th></tr>"
    body = []
    total_qty = Decimal("0")
    units: set[str] = set()
    for index, line in enumerate(bill.lines, start=1):
        note = packing_subline(line.box_count, line.qty_per_box, line.bundle_note)
        sub = f"<span class='sub'>{escape(note)}</span>" if note else ""
        disc = "" if money(line.discount_percent) == 0 else _rate(line.discount_percent)
        total_qty += line.quantity
        if line.unit:
            units.add(line.unit)
        hsn = f"<td>{escape(line.hsn or '')}</td>" if tax else ""
        body.append(
            "<tr>"
            f"<td class='center'>{index}</td>"
            f"<td><b>{escape(line.description)}</b>{sub}</td>"
            f"{hsn}"
            f"<td class='right'>{_qty(line.quantity)} {escape(line.unit)}</td>"
            f"<td class='right'>{_inr(line.rate)}</td>"
            f"<td>{escape(line.per or line.unit)}</td>"
            f"<td class='right'>{disc}</td>"
            f"<td class='right'>{_inr(line.amount)}</td>"
            "</tr>"
        )
    if money(bill.packing_charge) > 0:
        body.append(_charge_row("Packing Charge", bill.packing_charge, tax))
    if tax and money(bill.delivery) > 0:
        body.append(_charge_row("Freight", bill.delivery, tax))
    blanks = "<td></td>" * (7 if tax else 6)
    body.append(f"<tr class='spacer'><td></td>{blanks}</tr>")
    if tax:
        for name, amount in output_tax_rows(bill.lines, same_state=bill.same_state):
            body.append(_charge_row(name, amount, tax))
    qty_cell = _qty(total_qty) + (f" {escape(next(iter(units)))}" if len(units) == 1 else "")
    gap = "<td></td>" if tax else ""
    body.append(
        "<tr>"
        f"<td></td><td><b>Total</b></td>{gap}<td class='right'><b>{qty_cell}</b></td>"
        f"<td></td><td></td><td></td><td class='right'><b>{_inr(bill.total)}</b></td>"
        "</tr>"
    )
    return f"<table class='items'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _charge_row(name: str, amount: Decimal, tax: bool) -> str:
    hsn = "<td></td>" if tax else ""
    return (
        "<tr>"
        f"<td></td><td><b>{escape(name)}</b></td>{hsn}"
        "<td></td><td></td><td></td><td></td>"
        f"<td class='right'>{_inr(amount)}</td></tr>"
    )


def _words(bill) -> str:
    from app.api.routes.invoice.invoice_pdf import rupees_in_words

    balance = ""
    if bill.show_balance:
        balance = (
            f"<p>Previous Balance {_side(bill.previous_balance)}</p>"
            f"<p>Current Balance {_side(bill.current_balance)}</p>"
        )
    return (
        "<table><tr>"
        f"<td class='words'><p>Amount Chargeable (in words)</p><p><b>{escape(rupees_in_words(bill.total))}</b></p></td>"
        f"<td class='right'><p>E. &amp; O.E</p>{balance}</td>"
        "</tr></table>"
    )


def _hsn(bill) -> str:
    from app.api.routes.invoice.invoice_pdf import rupees_in_words

    rows = hsn_groups(bill.lines, same_state=bill.same_state)
    if bill.same_state:
        head = "<tr><th>HSN/SAC</th><th>Taxable Value</th><th>CGST Rate</th><th>CGST Amount</th><th>SGST Rate</th><th>SGST Amount</th><th>Total Tax Amount</th></tr>"
    else:
        head = "<tr><th>HSN/SAC</th><th>Taxable Value</th><th>IGST Rate</th><th>IGST Amount</th><th>Total Tax Amount</th></tr>"
    body = []
    taxable = money(0)
    tax = money(0)
    for row in rows:
        taxable = money(taxable + row["taxable"])
        tax = money(tax + row["total_tax"])
        if bill.same_state:
            body.append(
                "<tr>"
                f"<td>{escape(row['hsn'])}</td><td class='right'>{_inr(row['taxable'])}</td>"
                f"<td class='right'>{_rate(row['cgst_rate'])}%</td><td class='right'>{_inr(row['cgst'])}</td>"
                f"<td class='right'>{_rate(row['sgst_rate'])}%</td><td class='right'>{_inr(row['sgst'])}</td>"
                f"<td class='right'>{_inr(row['total_tax'])}</td></tr>"
            )
        else:
            body.append(
                "<tr>"
                f"<td>{escape(row['hsn'])}</td><td class='right'>{_inr(row['taxable'])}</td>"
                f"<td class='right'>{_rate(row['igst_rate'])}%</td><td class='right'>{_inr(row['igst'])}</td>"
                f"<td class='right'>{_inr(row['total_tax'])}</td></tr>"
            )
    total_cells = (
        f"<td class='right'>{_inr(taxable)}</td><td></td><td class='right'>{_inr(sum((row['cgst'] for row in rows), money(0)))}</td>"
        f"<td></td><td class='right'>{_inr(sum((row['sgst'] for row in rows), money(0)))}</td><td class='right'>{_inr(tax)}</td>"
        if bill.same_state
        else f"<td class='right'>{_inr(taxable)}</td><td></td><td class='right'>{_inr(tax)}</td><td class='right'>{_inr(tax)}</td>"
    )
    return (
        f"<table><thead>{head}</thead><tbody>{''.join(body)}"
        f"<tr><td><b>Total</b></td>{total_cells}</tr></tbody></table>"
        f"<p>Tax Amount (in words)</p><p><b>{escape(rupees_in_words(tax))}</b></p>"
    )


def _footer(bill, tax: bool) -> str:
    sign_name = bill.seller_name if tax else (bill.short_code or bill.seller_name or "Seller")
    bank = ""
    if tax or bill.show_bank:
        bank = (
            "<p><b>Company's Bank Details</b></p>"
            f"<p>Bank Name: {escape(bill.bank_name or '—')}</p>"
            f"<p>A/c No.: {escape(bill.bank_account or '—')}</p>"
            f"<p>Branch &amp; IFS Code: {escape(bill.bank_branch_ifsc or '—')}</p>"
        )
    jurisdiction = ""
    if tax and bill.jurisdiction:
        jurisdiction = f"<p class='center'><b>SUBJECT TO {escape(bill.jurisdiction.upper())} JURISDICTION</b></p>"
    return (
        "<table><tr>"
        f"<td>{bank}<p>Declaration</p><p class='muted'>We declare that this invoice shows the actual price of the goods described and that all particulars are true and correct.</p></td>"
        f"<td class='sign right'><p>for {escape(sign_name)}</p><p class='sign'></p><p>Authorised Signatory</p></td>"
        "</tr></table>"
        f"{jurisdiction}<p class='center muted'>This is a Computer Generated Invoice</p>"
    )


def _state_line(name: str, code: str) -> str:
    label = (name or "").strip()
    number = (code or "").strip()
    if label and number:
        return f"{label}, Code: {number}"
    return label or number


def _side(amount: Decimal) -> str:
    if amount < 0:
        return f"{_inr(abs(amount))} Cr"
    return f"{_inr(amount)} Dr"


def _inr(amount: Decimal) -> str:
    from app.api.routes.invoice.invoice_pdf import inr

    return escape(inr(money(amount), "₹"))


def _qty(value: Decimal) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text or "0"


def _rate(value: Decimal) -> str:
    return f"{money(value):f}".rstrip("0").rstrip(".") or "0"
