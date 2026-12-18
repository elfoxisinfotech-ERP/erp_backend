from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import delete, select

from app.api.routes.attachment.attachment_model import Attachment
from app.api.routes.attachment.attachment_services import AttachmentService
from app.api.routes.customer.customer_model import Customer
from app.api.routes.invoice.gst import financial_year, money, qty, split_gst
from app.api.routes.invoice.invoice_model import Invoice, InvoiceLine, InvoiceSequence, Payment
from app.api.routes.invoice.invoice_html import NON_TAX_KINDS, TAX_KIND
from app.api.routes.invoice.invoice_pdf import Bill, BillLine, render_invoice_pdf
from app.api.routes.invoice.invoice_schemas import (
    InvoiceDraft,
    InvoiceDraftLine,
    InvoiceIssue,
    InvoiceRead,
    PaymentCreate,
    PaymentRead,
)
from app.api.routes.product.product_model import MeasurementUnit, Product
from app.api.routes.sales.sales_model import SalesOrder, SalesOrderLine
from app.api.routes.settings.settings_model import CompanySettings
from app.api.routes.user.user_model import User
from app.config import auth_settings
from app.db.repository import commit_or_conflict, get_or_404

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class InvoiceService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_for_order(
        self,
        order: SalesOrder,
        lines: list[SalesOrderLine],
        customer: Customer,
        products: dict[UUID, Product],
        company: CompanySettings,
    ) -> Invoice:
        same_state = _same_state(company.state, customer.state)
        number = await self._next_number(company.invoice_prefix)
        invoice = Invoice(
            sales_order_id=order.id,
            customer_id=customer.id,
            number=number,
            same_state=same_state,
            delivery_charge=money(order.delivery_charge),
        )
        self.session.add(invoice)
        await self.session.flush()
        taxable = money(0)
        cgst = money(0)
        sgst = money(0)
        igst = money(0)
        for line in lines:
            product = products[line.product_id]
            line_taxable = money(line.quantity * line.unit_price)
            rate = product.gst_percent if line.gst else 0
            line_cgst, line_sgst, line_igst = split_gst(rate, line_taxable, same_state=same_state)
            self.session.add(
                InvoiceLine(
                    invoice_id=invoice.id,
                    product_id=product.id,
                    description=product.product_name,
                    hsn_code=product.hsn_code,
                    quantity=line.quantity,
                    unit_price=line.unit_price,
                    gst_rate=rate,
                    taxable_amount=line_taxable,
                    cgst_amount=line_cgst,
                    sgst_amount=line_sgst,
                    igst_amount=line_igst,
                )
            )
            taxable = money(taxable + line_taxable)
            cgst = money(cgst + line_cgst)
            sgst = money(sgst + line_sgst)
            igst = money(igst + line_igst)
        invoice.taxable_amount = taxable
        invoice.cgst_amount = cgst
        invoice.sgst_amount = sgst
        invoice.igst_amount = igst
        invoice.total_amount = money(taxable + cgst + sgst + igst + invoice.delivery_charge)
        self.session.add(invoice)
        await self.session.flush()
        return invoice

    async def get_invoice(self, invoice_id: UUID) -> InvoiceRead:
        invoice = await get_or_404(self.session, Invoice, invoice_id)
        return await self._read(invoice)

    async def get_for_order(self, order_id: UUID) -> InvoiceRead:
        invoice = await self.session.scalar(select(Invoice).where(Invoice.sales_order_id == order_id))
        if invoice is None:
            raise HTTPException(status_code=404, detail="Invoice not found")
        return await self._read(invoice)

    async def list_invoices(self) -> list[InvoiceRead]:
        rows = await self.session.scalars(select(Invoice).order_by(Invoice.created_at.desc()))
        return [await self._read(row) for row in rows]

    async def add_payment(self, invoice_id: UUID, data: PaymentCreate, actor: User) -> InvoiceRead:
        if data.method not in {"cash", "upi", "bank"}:
            raise HTTPException(status_code=400, detail="Payment method must be cash, upi, or bank")
        if data.attachment_id is None:
            raise HTTPException(status_code=400, detail="A photo of the payment is required")
        stored = await self.session.get(Attachment, data.attachment_id)
        if stored is None:
            raise HTTPException(status_code=400, detail="Payment photo was not found")
        invoice = await get_or_404(self.session, Invoice, invoice_id)
        payment = Payment(
            invoice_id=invoice.id,
            amount=money(data.amount),
            method=data.method,
            note=data.note,
            attachment_id=data.attachment_id,
            recorded_by_user_id=actor.id,
        )
        self.session.add(payment)
        invoice.amount_paid = money(invoice.amount_paid + payment.amount)
        if invoice.amount_paid <= 0:
            invoice.status = "unpaid"
        elif invoice.amount_paid < invoice.total_amount:
            invoice.status = "partial"
        else:
            invoice.status = "paid"
        self.session.add(invoice)
        from app.api.routes.activity.activity_services import record_activity

        await record_activity(
            self.session,
            kind="payments",
            summary=f"Customer payment {payment.amount} by {payment.method}",
            ref_type="invoice",
            ref_id=invoice.id,
            actor_id=actor.id,
            link="/accountant/payments",
        )
        await commit_or_conflict(self.session)
        return await self._read(invoice)

    async def _next_number(self, prefix: str) -> str:
        year = financial_year()
        result = await self.session.execute(
            select(InvoiceSequence).where(InvoiceSequence.financial_year == year).with_for_update()
        )
        sequence = result.scalar_one_or_none()
        if sequence is None:
            sequence = InvoiceSequence(financial_year=year, last_number=0)
            self.session.add(sequence)
            await self.session.flush()
        sequence.last_number += 1
        self.session.add(sequence)
        await self.session.flush()
        return f"{prefix}/{year}/{sequence.last_number:04d}"

    async def _read(self, invoice: Invoice) -> InvoiceRead:
        lines = list(
            await self.session.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id))
        )
        payments = list(
            await self.session.scalars(select(Payment).where(Payment.invoice_id == invoice.id))
        )
        customer = await self.session.get(Customer, invoice.customer_id)
        return InvoiceRead.model_validate(invoice).model_copy(
            update={
                "lines": lines,
                "payments": [PaymentRead.model_validate(row) for row in payments],
                "has_pdf": invoice.pdf_attachment_id is not None,
                "customer_name": customer.name if customer else None,
            }
        )

    async def draft_for_order(self, order_id: UUID) -> InvoiceDraft:
        order, customer, company, lines, products = await self._order_bundle(order_id)
        invoice = await self.session.scalar(select(Invoice).where(Invoice.sales_order_id == order.id))
        drafted: list[InvoiceDraftLine] = []
        for line in lines:
            product = products[line.product_id]
            unit = await self.session.get(MeasurementUnit, product.measurement_unit_id)
            drafted.append(
                InvoiceDraftLine(
                    line_id=line.id,
                    product_name=product.product_name,
                    quantity=line.quantity,
                    unit=line.custom_unit or (unit.abbreviation or unit.name if unit else "Nos"),
                    mrp=line.unit_price if line.unit_price > 0 else product.sale_price_without_gst,
                    catalog_price=product.sale_price_without_gst,
                    gst_percent=Decimal(0 if not order.gst_billing else (product.gst_percent if line.gst else 0)),
                )
            )
        return InvoiceDraft(
            customer_name=customer.name,
            customer_address=customer.address,
            customer_state=customer.state,
            customer_gst_number=customer.gst_number,
            customer_phone=customer.phone_number,
            delivery_charge=money(order.delivery_charge),
            same_state=_same_state(company.state, customer.state),
            seller_name=company.company_name,
            seller_gstin=company.gstin,
            lines=drafted,
            has_pdf=bool(invoice and invoice.pdf_attachment_id),
            invoice_id=invoice.id if invoice else None,
            invoice_number=invoice.number if invoice else None,
        )

    async def issue_for_order(
        self,
        order_id: UUID,
        data: InvoiceIssue,
        actor: User,
        attachments: AttachmentService,
    ) -> InvoiceRead:
        order, customer, company, lines, products = await self._order_bundle(order_id)
        by_id = {line.id: line for line in lines}
        if {item.line_id for item in data.lines} != set(by_id):
            raise HTTPException(status_code=400, detail="Set the MRP and GST for every line on the order")
        if not order.gst_billing and any(money(item.gst_percent) > 0 for item in data.lines):
            raise HTTPException(status_code=400, detail="A non-GST order cannot carry GST on this bill.")
        kind = TAX_KIND if order.gst_billing else (data.document_kind if data.document_kind in NON_TAX_KINDS else "BILL_OF_SUPPLY")
        invoice = await self.session.scalar(select(Invoice).where(Invoice.sales_order_id == order.id))
        same_state = _same_state(company.state, customer.state)
        if invoice is None:
            invoice = Invoice(
                sales_order_id=order.id,
                customer_id=customer.id,
                number=await self._next_number(company.invoice_prefix),
                same_state=same_state,
                delivery_charge=money(order.delivery_charge),
            )
            self.session.add(invoice)
            await self.session.flush()
        else:
            await self.session.execute(delete(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id))
            invoice.same_state = same_state
            invoice.delivery_charge = money(order.delivery_charge)
        taxable = money(0)
        cgst = money(0)
        sgst = money(0)
        igst = money(0)
        bill_lines: list[BillLine] = []
        for item in data.lines:
            line = by_id[item.line_id]
            product = products[line.product_id]
            unit = await self.session.get(MeasurementUnit, product.measurement_unit_id)
            rate = money(item.mrp)
            line_taxable = money(line.quantity * rate)
            gst_rate = money(0 if kind != TAX_KIND else item.gst_percent)
            line_cgst, line_sgst, line_igst = split_gst(gst_rate, line_taxable, same_state=same_state)
            line.unit_price = rate
            self.session.add(line)
            self.session.add(
                InvoiceLine(
                    invoice_id=invoice.id,
                    product_id=product.id,
                    description=product.product_name,
                    hsn_code=product.hsn_code,
                    quantity=qty(line.quantity),
                    unit_price=rate,
                    gst_rate=gst_rate,
                    taxable_amount=line_taxable,
                    cgst_amount=line_cgst,
                    sgst_amount=line_sgst,
                    igst_amount=line_igst,
                    discount_percent=money(item.discount_percent),
                    box_count=item.box_count,
                    qty_per_box=(item.qty_per_box or "").strip() or None,
                    bundle_note=(item.bundle_note or "").strip() or None,
                )
            )
            taxable = money(taxable + line_taxable)
            cgst = money(cgst + line_cgst)
            sgst = money(sgst + line_sgst)
            igst = money(igst + line_igst)
            bill_lines.append(
                BillLine(
                    description=product.product_name,
                    quantity=line.quantity,
                    rate=rate,
                    unit=(unit.abbreviation or unit.name) if unit else "Nos",
                    gst_percent=gst_rate,
                    amount=line_taxable,
                    hsn=product.hsn_code or "",
                    discount_percent=money(item.discount_percent),
                    box_count=item.box_count,
                    qty_per_box=item.qty_per_box or "",
                    bundle_note=item.bundle_note or "",
                    per=(unit.abbreviation or unit.name) if unit else "Nos",
                )
            )
        invoice.taxable_amount = taxable
        invoice.cgst_amount = cgst
        invoice.sgst_amount = sgst
        invoice.igst_amount = igst
        invoice.packing_charge = money(data.packing_charge)
        invoice.document_kind = kind
        invoice.eway_bill_no = data.eway_bill_no.strip() or None
        invoice.transporter_name = data.transporter_name.strip() or None
        invoice.reverse_charge = data.reverse_charge if kind == TAX_KIND else False
        invoice.show_balance = data.show_balance
        invoice.irn = data.irn.strip() or None
        invoice.payment_terms = data.payment_terms.strip()
        invoice.reference_text = data.reference_text.strip()
        invoice.buyer_order_no = data.buyer_order_no.strip()
        invoice.total_amount = money(
            taxable + cgst + sgst + igst + invoice.delivery_charge + invoice.packing_charge
        )
        if invoice.amount_paid <= 0:
            invoice.status = "unpaid"
        elif invoice.amount_paid < invoice.total_amount:
            invoice.status = "partial"
        else:
            invoice.status = "paid"
        self.session.add(invoice)
        await self.session.flush()
        previous = await self._outstanding(customer.id, exclude=invoice.id)
        current = money(previous + invoice.total_amount - invoice.amount_paid)
        invoice.previous_balance_snapshot = previous
        invoice.current_balance_snapshot = current
        payload = render_invoice_pdf(
            Bill(
                number=invoice.number,
                dated=_bill_date(invoice.created_at),
                buyer_name=customer.name,
                buyer_address=customer.address,
                buyer_state=customer.state,
                buyer_gstin=customer.gst_number or "",
                buyer_phone=customer.phone_number,
                order_ref=str(order.id).split("-")[0].upper(),
                notes=order.notes or "",
                lines=bill_lines,
                taxable=invoice.taxable_amount,
                cgst=invoice.cgst_amount,
                sgst=invoice.sgst_amount,
                igst=invoice.igst_amount,
                delivery=invoice.delivery_charge,
                total=invoice.total_amount,
                same_state=invoice.same_state,
                previous_balance=previous,
                current_balance=current,
                seller_gstin=company.gstin,
                seller_address=company.address,
                seller_state=company.state,
                document_kind=kind,
                copies=1 if kind != TAX_KIND and data.copies == 1 else 2,
                include_triplicate=bool(company.invoice_triplicate) and kind == TAX_KIND,
                seller_name=company.company_name,
                seller_phone=company.phone,
                seller_email=company.email,
                seller_state_code=company.state_code,
                short_code=company.short_code,
                eway_bill_no=invoice.eway_bill_no or "",
                payment_terms=invoice.payment_terms,
                reference=invoice.reference_text,
                buyer_order_no=invoice.buyer_order_no,
                transporter_name=invoice.transporter_name or "",
                terms_of_delivery=invoice.transporter_name or "",
                bank_name=company.bank_name,
                bank_account=company.bank_account,
                bank_branch_ifsc=company.bank_branch_ifsc,
                jurisdiction=company.jurisdiction_state or company.state,
                reverse_charge=invoice.reverse_charge if kind == TAX_KIND else None,
                irn=invoice.irn or "",
                show_balance=invoice.show_balance,
                show_bank=kind == TAX_KIND or company.show_bank_on_nontax,
                packing_charge=invoice.packing_charge,
                logo_src=company.logo_url,
            )
        )
        completed_at = order.updated_at if order.status in {"delivered", "dispatched"} else None
        filename = _bill_filename(customer.name, completed_at)
        stored = await attachments.store_bytes(
            self.session,
            filename=filename,
            content_type="application/pdf",
            payload=payload,
            actor=actor,
        )
        invoice.pdf_attachment_id = stored.id
        self.session.add(invoice)
        await commit_or_conflict(self.session)
        return await self._read(invoice)

    async def pdf_file(self, invoice_id: UUID, attachments: AttachmentService) -> tuple[bytes, str]:
        invoice = await get_or_404(self.session, Invoice, invoice_id)
        if invoice.pdf_attachment_id is None:
            raise HTTPException(status_code=404, detail="This invoice has no PDF yet")
        stored = await get_or_404(self.session, Attachment, invoice.pdf_attachment_id)
        return await attachments.read_bytes(stored.object_key), stored.filename

    async def _order_bundle(
        self, order_id: UUID
    ) -> tuple[SalesOrder, Customer, CompanySettings, list[SalesOrderLine], dict[UUID, Product]]:
        order = await get_or_404(self.session, SalesOrder, order_id)
        customer = await get_or_404(self.session, Customer, order.customer_id)
        company = await self.session.scalar(select(CompanySettings))
        if company is None:
            raise HTTPException(status_code=400, detail="Company settings are missing")
        lines = list(
            await self.session.scalars(select(SalesOrderLine).where(SalesOrderLine.sales_order_id == order.id))
        )
        products: dict[UUID, Product] = {}
        for line in lines:
            product = await self.session.get(Product, line.product_id)
            if product is None:
                raise HTTPException(status_code=404, detail="A product on this order no longer exists")
            products[product.id] = product
        return order, customer, company, lines, products

    async def _outstanding(self, customer_id: UUID, *, exclude: UUID) -> Decimal:
        rows = await self.session.scalars(
            select(Invoice).where(
                Invoice.customer_id == customer_id,
                Invoice.id != exclude,
                Invoice.pdf_attachment_id.is_not(None),
            )
        )
        total = money(0)
        for row in rows:
            total = money(total + row.total_amount - row.amount_paid)
        return total


def _bill_filename(customer_name: str, completed_at: datetime | None) -> str:
    words = [word for word in (customer_name or "Order").split() if len(word) > 2]
    initials = "".join(character for word in words for character in word[0].upper() if character.isalpha())
    initials = initials or "SO"
    if completed_at is None:
        return f"{initials}.pdf"
    moment = completed_at if completed_at.tzinfo else completed_at.replace(tzinfo=timezone.utc)
    local = moment.astimezone(ZoneInfo(auth_settings.APP_TIMEZONE))
    return f"{initials}-{local:%d-%m-%Y}.pdf"


def _bill_date(moment: datetime) -> str:
    current = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    local = current.astimezone(ZoneInfo(auth_settings.APP_TIMEZONE))
    return f"{local.day:02d}-{_MONTHS[local.month - 1]}-{str(local.year)[-2:]}"


def _same_state(company_state: str, customer_state: str) -> bool:
    left = company_state.strip().lower()
    right = customer_state.strip().lower()
    if not left or not right:
        return True
    return left == right
