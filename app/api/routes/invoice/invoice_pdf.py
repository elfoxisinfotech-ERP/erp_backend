"""Render one invoice PDF from the stored bill. GST and non-tax use separate sheets."""

from dataclasses import dataclass, field
from decimal import Decimal

from app.api.routes.invoice.invoice_html import render_invoice_html

_ONES = [
    "",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


@dataclass(frozen=True)
class BillLine:
    description: str
    quantity: Decimal
    rate: Decimal
    unit: str
    gst_percent: Decimal
    amount: Decimal
    hsn: str = ""
    discount_percent: Decimal = Decimal("0")
    box_count: int | None = None
    qty_per_box: str = ""
    bundle_note: str = ""
    per: str = ""


@dataclass(frozen=True)
class Bill:
    number: str
    dated: str
    buyer_name: str
    buyer_address: str
    buyer_state: str
    buyer_gstin: str
    buyer_phone: str
    order_ref: str
    notes: str
    lines: list[BillLine]
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    delivery: Decimal
    total: Decimal
    same_state: bool
    previous_balance: Decimal
    current_balance: Decimal
    seller_gstin: str
    seller_address: str
    seller_state: str
    document_kind: str = "TAX_INVOICE"
    copies: int = 2
    include_triplicate: bool = False
    seller_name: str = ""
    seller_phone: str = ""
    seller_email: str = ""
    seller_state_code: str = ""
    buyer_state_code: str = ""
    short_code: str = ""
    eway_bill_no: str = ""
    payment_terms: str = ""
    reference: str = ""
    other_references: str = ""
    buyer_order_no: str = ""
    buyer_order_date: str = ""
    terms_of_delivery: str = ""
    transporter_name: str = ""
    bank_name: str = ""
    bank_account: str = ""
    bank_branch_ifsc: str = ""
    jurisdiction: str = ""
    reverse_charge: bool | None = None
    irn: str = ""
    show_balance: bool = False
    show_bank: bool = False
    packing_charge: Decimal = field(default_factory=lambda: Decimal("0"))
    logo_src: str = ""


def render_invoice_pdf(bill: Bill) -> bytes:
    from weasyprint import HTML

    return HTML(string=render_invoice_html(bill)).write_pdf()


def rupees_in_words(amount: Decimal) -> str:
    quantized = amount.quantize(Decimal("0.01"))
    rupees = int(quantized)
    paise = int((quantized - rupees) * 100)
    words = f"INR {_indian(rupees)}"
    if paise:
        words += f" and {_indian(paise)} Paise"
    return f"{words} Only"


def inr(amount: Decimal, rupee: str = "Rs.") -> str:
    sign = "-" if amount < 0 else ""
    whole, frac = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while head:
            groups.append(head[-2:])
            head = head[:-2]
        whole = ",".join(reversed(groups)) + "," + tail
    return f"{sign}{rupee} {whole}.{frac}"


def _indian(value: int) -> str:
    if value == 0:
        return "Zero"
    crore, value = divmod(value, 10_000_000)
    lakh, value = divmod(value, 100_000)
    thousand, rest = divmod(value, 1_000)
    parts: list[str] = []
    if crore:
        parts.append(f"{_upto999(crore)} Crore")
    if lakh:
        parts.append(f"{_upto99(lakh)} Lakh")
    if thousand:
        parts.append(f"{_upto99(thousand)} Thousand")
    if rest:
        parts.append(_upto999(rest))
    return " ".join(parts)


def _upto99(value: int) -> str:
    if value < 20:
        return _ONES[value]
    ten, one = divmod(value, 10)
    if one:
        return f"{_TENS[ten]} {_ONES[one]}"
    return _TENS[ten]


def _upto999(value: int) -> str:
    hundred, rest = divmod(value, 100)
    parts: list[str] = []
    if hundred:
        parts.append(f"{_ONES[hundred]} Hundred")
    if rest:
        parts.append(_upto99(rest))
    return " ".join(parts)
