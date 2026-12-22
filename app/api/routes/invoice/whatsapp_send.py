"""Send the stored invoice PDF. Does not recalculate the bill."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.api.routes.attachment.attachment_model import Attachment
from app.api.routes.attachment.attachment_services import AttachmentService
from app.api.routes.customer.customer_model import Customer
from app.api.routes.invoice.invoice_model import Invoice
from app.api.routes.invoice.whatsapp_model import WhatsAppMessageLog
from app.api.routes.sales.sales_model import SalesOrder
from app.api.routes.user.user_model import User
from app.db.base import utcnow
from app.db.repository import commit_or_conflict, get_or_404
from app.api.routes.invoice.invoice_html import document_title
from app.utility.whatsapp import (
    WhatsAppConfigError,
    WhatsAppNumberError,
    WhatsAppSendError,
    format_rupees,
    next_delivery_status,
    pdf_filename,
    require_challan_config,
    require_send_config,
    send_document_template,
    send_media_template,
    whatsapp_destination,
)

_SENDING_WINDOW = timedelta(seconds=15)


class WhatsAppPreview(BaseModel):
    route_label: str
    masked_number: str
    document_number: str
    document_label: str
    last_status: str | None = None
    last_sent_at: datetime | None = None


class WhatsAppSendBody(BaseModel):
    confirm: bool = False
    resend: bool = False


class WhatsAppSendRead(BaseModel):
    status: str
    sent_at: datetime | None
    route_label: str
    masked_number: str
    document_number: str
    document_label: str


class WhatsAppInvoiceSend:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def preview(self, invoice_id: UUID) -> WhatsAppPreview:
        invoice, customer, order = await self._bundle(invoice_id)
        destination = self._destination(customer)
        label = document_title(invoice.document_kind)
        latest = await self._latest(invoice.id)
        return WhatsAppPreview(
            route_label=destination.route_label,
            masked_number=destination.masked_number,
            document_number=invoice.number,
            document_label=label,
            last_status=latest.status if latest else None,
            last_sent_at=latest.sent_at if latest else None,
        )

    async def send(
        self,
        invoice_id: UUID,
        body: WhatsAppSendBody,
        actor: User,
        attachments: AttachmentService,
    ) -> WhatsAppSendRead:
        if not body.confirm:
            raise HTTPException(
                status_code=400,
                detail="Confirm the WhatsApp send before it is sent.",
            )
        try:
            settings = require_send_config()
        except WhatsAppConfigError as exc:
            raise HTTPException(status_code=503, detail=exc.detail) from exc
        invoice, customer, order = await self._bundle(invoice_id)
        if not customer.whatsapp_opt_in:
            raise HTTPException(
                status_code=400,
                detail="This customer has opted out of WhatsApp.",
            )
        destination = self._destination(customer)
        label = document_title(invoice.document_kind)
        client_name = customer.name
        document_number = invoice.number
        total = format_rupees(invoice.total_amount)
        invoice_id_value = invoice.id
        customer_id = customer.id
        await self._guard_double_click(invoice.id, resend=body.resend)
        stored, payload = await self._pdf(invoice, attachments)
        content_type = stored.content_type
        filename = pdf_filename(document_number)
        log = WhatsAppMessageLog(
            invoice_id=invoice_id_value,
            customer_id=customer_id,
            recipient_phone=destination.phone,
            doc_type=label,
            template_name=settings.META_WHATSAPP_TEMPLATE_INVOICE,
            status="SENDING",
            sent_by_user_id=actor.id,
        )
        self.session.add(log)
        await commit_or_conflict(self.session)
        await self.session.refresh(log)
        try:
            result = await send_document_template(
                destination.phone,
                payload,
                filename,
                settings.META_WHATSAPP_TEMPLATE_INVOICE,
                [client_name, label, document_number, total],
                content_type=content_type,
                settings=settings,
            )
        except WhatsAppSendError as exc:
            await self._fail(log, exc.code, exc.detail, exc.media_id)
            raise HTTPException(status_code=502, detail=exc.detail) from exc
        except WhatsAppConfigError as exc:
            await self._fail(log, None, exc.detail, None)
            raise HTTPException(status_code=503, detail=exc.detail) from exc
        sent_at = utcnow()
        log.status = "SENT"
        log.meta_media_id = result.meta_media_id
        log.meta_wamid = result.meta_wamid
        log.sent_at = sent_at
        log.updated_at = sent_at
        self.session.add(log)
        await commit_or_conflict(self.session)
        return WhatsAppSendRead(
            status="SENT",
            sent_at=sent_at,
            route_label=destination.route_label,
            masked_number=destination.masked_number,
            document_number=document_number,
            document_label=label,
        )

    async def _bundle(self, invoice_id: UUID) -> tuple[Invoice, Customer, SalesOrder]:
        invoice = await get_or_404(self.session, Invoice, invoice_id)
        if invoice.pdf_attachment_id is None:
            raise HTTPException(status_code=404, detail="This invoice has no PDF yet")
        customer = await get_or_404(self.session, Customer, invoice.customer_id)
        order = await get_or_404(self.session, SalesOrder, invoice.sales_order_id)
        return invoice, customer, order

    async def _pdf(self, invoice: Invoice, attachments: AttachmentService) -> tuple[Attachment, bytes]:
        stored = await get_or_404(self.session, Attachment, invoice.pdf_attachment_id)
        payload = await attachments.read_bytes(stored.object_key)
        return stored, payload

    def _destination(self, customer: Customer):
        try:
            return whatsapp_destination(customer)
        except WhatsAppNumberError as exc:
            raise HTTPException(status_code=400, detail=exc.detail) from exc

    async def _latest(self, invoice_id: UUID) -> WhatsAppMessageLog | None:
        return await self.session.scalar(
            select(WhatsAppMessageLog)
            .where(WhatsAppMessageLog.invoice_id == invoice_id)
            .order_by(WhatsAppMessageLog.created_at.desc())
        )

    async def _guard_double_click(self, invoice_id: UUID, *, resend: bool) -> None:
        if resend:
            return
        cutoff = datetime.now(timezone.utc) - _SENDING_WINDOW
        pending = await self.session.scalar(
            select(WhatsAppMessageLog).where(
                WhatsAppMessageLog.invoice_id == invoice_id,
                WhatsAppMessageLog.status == "SENDING",
                WhatsAppMessageLog.created_at >= cutoff,
            )
        )
        if pending is not None:
            raise HTTPException(
                status_code=409,
                detail="A WhatsApp send for this invoice is already in progress.",
            )

    async def _fail(
        self,
        log: WhatsAppMessageLog,
        code: str | None,
        detail: str,
        media_id: str | None,
    ) -> None:
        log.status = "FAILED"
        log.error_code = code
        log.error_detail = detail[:500]
        log.meta_media_id = media_id or log.meta_media_id
        log.updated_at = utcnow()
        self.session.add(log)
        await commit_or_conflict(self.session)


def status_events(payload: dict) -> list[dict]:
    events: list[dict] = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            for item in value.get("statuses") or []:
                if isinstance(item, dict) and item.get("id"):
                    events.append(item)
    return events


async def apply_status_payload(session: AsyncSession, payload: dict) -> None:
    changed = False
    for item in status_events(payload):
        row = await session.scalar(
            select(WhatsAppMessageLog).where(WhatsAppMessageLog.meta_wamid == str(item["id"]))
        )
        if row is None:
            continue
        nxt = next_delivery_status(row.status, str(item.get("status") or ""))
        if nxt is None:
            continue
        row.status = nxt
        row.updated_at = utcnow()
        if nxt == "FAILED":
            errors = item.get("errors") or []
            first = errors[0] if isinstance(errors, list) and errors else {}
            if isinstance(first, dict):
                code = first.get("code")
                row.error_code = str(code) if code is not None else None
                text = str(first.get("title") or first.get("message") or "").strip()
                row.error_detail = text[:500] or None
        session.add(row)
        changed = True
    if changed:
        await commit_or_conflict(session)


class WhatsAppChallanSend:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def preview(self, order_id: UUID) -> WhatsAppPreview:
        order, customer, stored = await self._bundle(order_id)
        destination = self._destination(customer)
        return WhatsAppPreview(
            route_label=destination.route_label,
            masked_number=destination.masked_number,
            document_number=str(order.id)[:8].upper(),
            document_label="Challan",
        )

    async def send(
        self,
        order_id: UUID,
        body: WhatsAppSendBody,
        actor: User,
        attachments: AttachmentService,
    ) -> WhatsAppSendRead:
        if not body.confirm:
            raise HTTPException(status_code=400, detail="Confirm the WhatsApp send before it is sent.")
        order, customer, stored = await self._bundle(order_id)
        if not customer.whatsapp_opt_in:
            raise HTTPException(status_code=400, detail="This customer has opted out of WhatsApp.")
        try:
            settings, template_name = require_challan_config(stored.content_type)
        except WhatsAppConfigError as exc:
            raise HTTPException(status_code=503, detail=exc.detail) from exc
        destination = self._destination(customer)
        payload = await attachments.read_bytes(stored.object_key)
        try:
            result = await send_media_template(
                destination.phone,
                payload,
                stored.filename or "challan",
                template_name,
                [customer.name, "Challan", str(order.id)[:8].upper(), order.vehicle_plate or "-"],
                content_type=stored.content_type,
                settings=settings,
            )
        except WhatsAppSendError as exc:
            raise HTTPException(status_code=502, detail=exc.detail) from exc
        except WhatsAppConfigError as exc:
            raise HTTPException(status_code=503, detail=exc.detail) from exc
        return WhatsAppSendRead(
            status="SENT",
            sent_at=utcnow(),
            route_label=destination.route_label,
            masked_number=destination.masked_number,
            document_number=str(order.id)[:8].upper(),
            document_label="Challan",
        )

    async def _bundle(self, order_id: UUID) -> tuple[SalesOrder, Customer, Attachment]:
        order = await get_or_404(self.session, SalesOrder, order_id)
        if order.receipt_attachment_id is None:
            raise HTTPException(status_code=404, detail="Upload the challan photo before sending it.")
        customer = await get_or_404(self.session, Customer, order.customer_id)
        stored = await get_or_404(self.session, Attachment, order.receipt_attachment_id)
        return order, customer, stored

    def _destination(self, customer: Customer):
        try:
            return whatsapp_destination(customer)
        except WhatsAppNumberError as exc:
            raise HTTPException(status_code=400, detail=exc.detail) from exc
