from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.api.routes.sales.sales_model import Sale
from app.api.routes.sales.sales_schemas import SaleCreate, SaleRead, SaleUpdate, SalesOrderCreate, SalesOrderRead
from app.api.routes.user.user_model import User
from app.api.schemas.pagination import PaginatedResponse, PaginationParams
from app.db.repository import (
    commit_or_conflict,
    create_model,
    delete_model,
    get_or_404,
    list_models,
    to_page,
    update_model,
)

ORDER_STATUSES = {"initiated", "process", "in_delivery", "delivered", "cancelled"}
_LEGACY_STATUS = {"open": "initiated", "dispatched": "delivered"}


def canonical_status(status: str) -> str:
    return _LEGACY_STATUS.get(status, status)


class SalesService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_sales(self, pagination: PaginationParams) -> PaginatedResponse[SaleRead]:
        rows, total = await list_models(self.session, Sale, pagination)
        return to_page([SaleRead.model_validate(row) for row in rows], total, pagination)

    async def get_sale(self, sale_id: UUID) -> SaleRead:
        return SaleRead.model_validate(await get_or_404(self.session, Sale, sale_id))

    async def create_sale(self, data: SaleCreate) -> SaleRead:
        row = await create_model(self.session, Sale, data)
        return SaleRead.model_validate(row)

    async def update_sale(self, sale_id: UUID, data: SaleUpdate) -> SaleRead:
        row = await update_model(self.session, Sale, sale_id, data)
        return SaleRead.model_validate(row)

    async def delete_sale(self, sale_id: UUID) -> None:
        await delete_model(self.session, Sale, sale_id)


class SalesOrderService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_orders(self, *, show_prices: bool) -> list[SalesOrderRead]:
        import json

        from sqlalchemy import text

        from app.api.routes.sales.sales_schemas import SalesOrderLineRead

        rows = (
            await self.session.execute(
                text(
                    """
                    SELECT
                      o.id,
                      o.customer_id,
                      c.name AS customer_name,
                      o.notes,
                      o.status,
                      o.packaging_user_id,
                      nullif(btrim(concat(u.first_name, ' ', coalesce(u.last_name, ''))), '') AS packaging_name,
                      o.delivery_charge,
                      o.dispatch_by,
                      o.turnaround_days,
                      o.gst_billing,
                      o.transport_mode,
                      o.driver_name,
                      o.carrier_phone,
                      o.vehicle_plate,
                      o.receipt_attachment_id,
                      c.address AS customer_address,
                      coalesce((
                        SELECT json_agg(json_build_object(
                          'id', l.id,
                          'product_id', l.product_id,
                          'product_name', p.product_name,
                          'product_type', p.product_type,
                          'quantity', l.quantity::text,
                          'held_quantity', l.held_quantity::text,
                          'unit_price', l.unit_price::text,
                          'shortfall_choice', l.shortfall_choice,
                          'source_purchase_order_id', l.source_purchase_order_id
                        ) ORDER BY l.created_at)
                        FROM sales_order_lines l
                        LEFT JOIN products p ON p.id = l.product_id
                        WHERE l.sales_order_id = o.id
                      ), '[]'::json) AS lines,
                      i.id AS invoice_id,
                      (i.pdf_attachment_id IS NOT NULL) AS invoice_has_pdf,
                      i.total_amount AS invoice_total,
                      i.amount_paid AS invoice_amount_paid,
                      (
                        SELECT l.status FROM whatsapp_message_logs l
                        WHERE l.invoice_id = i.id
                        ORDER BY l.created_at DESC
                        LIMIT 1
                      ) AS last_whatsapp_status,
                      (
                        SELECT l.sent_at FROM whatsapp_message_logs l
                        WHERE l.invoice_id = i.id
                        ORDER BY l.created_at DESC
                        LIMIT 1
                      ) AS last_whatsapp_sent_at,
                      o.updated_at
                    FROM sales_orders o
                    LEFT JOIN customers c ON c.id = o.customer_id
                    LEFT JOIN users u ON u.id = o.packaging_user_id
                    LEFT JOIN invoices i ON i.sales_order_id = o.id
                    ORDER BY o.created_at DESC
                    """
                )
            )
        ).mappings().all()
        rendered: list[SalesOrderRead] = []
        for row in rows:
            lines = row["lines"]
            if isinstance(lines, str):
                lines = json.loads(lines)
            rendered.append(
                SalesOrderRead(
                    id=row["id"],
                    customer_id=row["customer_id"],
                    customer_name=row["customer_name"],
                    notes=row["notes"],
                    status=canonical_status(row["status"]),
                    packaging_user_id=row["packaging_user_id"],
                    packaging_name=row["packaging_name"],
                    delivery_charge=row["delivery_charge"] if show_prices else 0,
                    dispatch_by=row["dispatch_by"],
                    turnaround_days=row["turnaround_days"],
                    gst_billing=row["gst_billing"],
                    transport_mode=row["transport_mode"],
                    driver_name=row["driver_name"],
                    carrier_phone=row["carrier_phone"],
                    vehicle_plate=row["vehicle_plate"],
                    receipt_attachment_id=row["receipt_attachment_id"],
                    customer_address=row["customer_address"],
                    lines=[
                        SalesOrderLineRead(
                            id=line["id"],
                            product_id=line["product_id"],
                            product_name=line["product_name"],
                            product_type=line.get("product_type"),
                            quantity=line["quantity"],
                            held_quantity=line["held_quantity"],
                            unit_price=line["unit_price"] if show_prices else None,
                            shortfall_choice=line["shortfall_choice"],
                            source_purchase_order_id=line.get("source_purchase_order_id"),
                        )
                        for line in lines or []
                    ],
                    invoice_id=row["invoice_id"],
                    invoice_has_pdf=bool(row["invoice_has_pdf"]),
                    invoice_total=row["invoice_total"] if show_prices else None,
                    invoice_amount_paid=row["invoice_amount_paid"] if show_prices else None,
                    last_whatsapp_status=row["last_whatsapp_status"],
                    last_whatsapp_sent_at=row["last_whatsapp_sent_at"],
                    updated_at=row["updated_at"],
                )
            )
        return await self._with_flags(rendered)

    async def _with_flags(self, orders: list[SalesOrderRead]) -> list[SalesOrderRead]:
        if not orders:
            return orders
        from app.api.routes.production.production_model import ProductionJob, ProductionJobStage

        ids = [order.id for order in orders]
        jobs = list(
            await self.session.scalars(
                select(ProductionJob).where(
                    ProductionJob.source == "sales_shortfall",
                    ProductionJob.source_id.in_(ids),  # type: ignore[attr-defined]
                    ProductionJob.status.notin_(["cancelled", "completed"]),
                )
            )
        )
        problem_by_job: dict[UUID, str] = {}
        if jobs:
            stages = list(
                await self.session.scalars(
                    select(ProductionJobStage).where(
                        ProductionJobStage.job_id.in_([job.id for job in jobs]),  # type: ignore[attr-defined]
                        ProductionJobStage.problem_reason.is_not(None),
                    )
                )
            )
            problem_by_job = {stage.job_id: stage.problem_reason or "" for stage in stages}
        flags: dict[UUID, dict] = {}
        for job in jobs:
            if job.source_id is None:
                continue
            slot = flags.setdefault(
                job.source_id,
                {
                    "blocked_material": False,
                    "blocked_problem": False,
                    "problem_reason": None,
                    "job_due_at": None,
                },
            )
            if job.status == "pending":
                slot["blocked_material"] = True
            reason = problem_by_job.get(job.id)
            if reason:
                slot["blocked_problem"] = True
                slot["problem_reason"] = reason
            if job.due_at is not None and (slot["job_due_at"] is None or job.due_at < slot["job_due_at"]):
                slot["job_due_at"] = job.due_at
        return [order.model_copy(update=flags.get(order.id, {})) for order in orders]

    async def delete_dispatched(self) -> int:
        from sqlalchemy import delete

        from app.api.routes.invoice.invoice_model import Invoice, InvoiceLine, Payment
        from app.api.routes.sales.sales_model import SalesOrder

        order_ids = list(
            await self.session.scalars(
                select(SalesOrder.id).where(SalesOrder.status.in_(("dispatched", "delivered")))
            )
        )
        if not order_ids:
            return 0
        invoice_ids = list(
            await self.session.scalars(select(Invoice.id).where(Invoice.sales_order_id.in_(order_ids)))
        )
        if invoice_ids:
            await self.session.execute(delete(Payment).where(Payment.invoice_id.in_(invoice_ids)))
            await self.session.execute(delete(InvoiceLine).where(InvoiceLine.invoice_id.in_(invoice_ids)))
            await self.session.execute(delete(Invoice).where(Invoice.id.in_(invoice_ids)))
        await self.session.execute(delete(SalesOrder).where(SalesOrder.id.in_(order_ids)))
        await commit_or_conflict(self.session)
        return len(order_ids)

    async def get_order(self, order_id: UUID, *, show_prices: bool) -> SalesOrderRead:
        from app.api.routes.sales.sales_model import SalesOrder

        return await self._read(await get_or_404(self.session, SalesOrder, order_id), show_prices)

    async def create_order(self, data: SalesOrderCreate, actor: User, *, show_prices: bool) -> SalesOrderRead:
        from app.api.routes.customer.customer_model import Customer
        from app.api.routes.invoice.gst import claim, qty
        from app.api.routes.notification.notification_services import notify
        from app.api.routes.operation.operation_model import Operation
        from app.api.routes.production.production_schemas import ProductionJobCreate
        from app.api.routes.production.production_services import ProductionService
        from app.api.routes.purchase_order.purchase_order_model import PurchaseRequest
        from app.api.routes.sales.sales_model import SalesOrder, SalesOrderLine
        from app.api.routes.settings.settings_model import CompanySettings
        from app.api.routes.inventory.inventory_services import InventoryService, users_for_operation

        customer = await get_or_404(self.session, Customer, data.customer_id)
        company = await self.session.scalar(select(CompanySettings))
        if company is None:
            raise HTTPException(status_code=400, detail="Company settings are missing")
        packaging_user_id = data.packaging_user_id
        if packaging_user_id is None:
            packaging = await self.session.scalar(select(Operation).where(Operation.name == "packaging"))
            if packaging is not None:
                managers = await users_for_operation(self.session, packaging.id)
                packaging_user_id = managers[0] if managers else None
        mode = (data.transport_mode or "").strip().lower()
        if mode not in {"truck", "handcart", "staff_vehicle"}:
            raise HTTPException(status_code=400, detail="Choose truck, hand cart, or staff pickup")
        driver = (data.driver_name or "").strip() or None
        phone = (data.carrier_phone or "").strip() or None
        plate = (data.vehicle_plate or "").strip().upper() or None
        if mode == "truck" and (not plate or not driver):
            raise HTTPException(status_code=400, detail="A truck needs the licence plate and the driver's name")
        if mode == "handcart" and (not driver or not phone):
            raise HTTPException(status_code=400, detail="A hand cart needs the person's name and phone")
        if mode == "staff_vehicle" and not data.pickup_user_id:
            raise HTTPException(status_code=400, detail="Choose the staff member who will take the company vehicle")
        order = SalesOrder(
            customer_id=customer.id,
            notes=data.notes,
            status="initiated",
            packaging_user_id=packaging_user_id,
            created_by_user_id=actor.id,
            delivery_charge=company.delivery_charge,
            dispatch_by=data.dispatch_by,
            turnaround_days=data.turnaround_days,
            gst_billing=data.gst_billing,
            transport_mode=mode,
            driver_name=driver,
            carrier_phone=phone,
            vehicle_plate=plate,
            pickup_user_id=data.pickup_user_id,
        )
        self.session.add(order)
        await self.session.flush()
        inventory = InventoryService(self.session)
        for item in data.lines:
            product = await inventory.lock_product(item.product_id)
            free = await inventory.available_product(product)
            held, shortfall = claim(free, item.quantity)
            if shortfall > 0 and item.shortfall_choice not in {"make", "buy"}:
                raise HTTPException(
                    status_code=400,
                    detail=f"Choose make or buy for the shortfall of {product.product_name}",
                )
            line = SalesOrderLine(
                sales_order_id=order.id,
                product_id=product.id,
                quantity=qty(item.quantity),
                held_quantity=held,
                unit_price=product.sale_price_without_gst,
                shortfall_choice=item.shortfall_choice if shortfall > 0 else None,
                custom_unit=(item.custom_unit or "").strip() or None,
                gst=item.gst,
                source_purchase_order_id=item.source_purchase_order_id,
            )
            self.session.add(line)
            await self.session.flush()
            if held > 0:
                reservation = await inventory.hold(
                    quantity=held,
                    source_type="sales_order_line",
                    source_id=line.id,
                    product_id=product.id,
                )
                line.reservation_id = reservation.id
                self.session.add(line)
            if shortfall > 0:
                if item.shortfall_choice == "make":
                    days = max(int(product.make_days or 0) + int(product.ship_days or 0), 1)
                    await ProductionService(self.session).create_job(
                        ProductionJobCreate(
                            product_id=product.id,
                            quantity=shortfall,
                            estimated_minutes=days * 24 * 60,
                            notes=f"Shortfall for sales order {order.id}",
                            source="sales_shortfall",
                            source_id=order.id,
                            deadline=order.dispatch_by,
                        ),
                        actor,
                        commit=False,
                    )
                else:
                    self.session.add(
                        PurchaseRequest(
                            product_id=product.id,
                            quantity=shortfall,
                            source="sales_shortfall",
                            source_id=order.id,
                        )
                    )
        if packaging_user_id is not None:
            await notify(
                self.session,
                [packaging_user_id],
                title="A sales order needs packaging",
                body=customer.name,
                kind="packaging",
                link="/staff",
            )
        await commit_or_conflict(self.session)
        return await self._read(order, show_prices)

    async def assign_packaging(self, order_id: UUID, user_id: UUID, *, show_prices: bool) -> SalesOrderRead:
        from app.api.routes.notification.notification_services import notify
        from app.api.routes.sales.sales_model import SalesOrder

        order = await get_or_404(self.session, SalesOrder, order_id)
        order.packaging_user_id = user_id
        self.session.add(order)
        await notify(
            self.session,
            [user_id],
            title="A packaging task was assigned to you",
            body="Open staff work to see the order.",
            kind="packaging",
            link="/staff",
        )
        await commit_or_conflict(self.session)
        return await self._read(order, show_prices)

    async def set_status(
        self, order_id: UUID, status: str, actor: User, *, show_prices: bool, sources: list | None = None
    ) -> SalesOrderRead:
        from app.api.routes.sales.sales_model import SalesOrder

        order = await get_or_404(self.session, SalesOrder, order_id)
        current = canonical_status(order.status)
        target = canonical_status(status.strip().lower().replace(" ", "_"))
        if target not in ORDER_STATUSES:
            raise HTTPException(
                status_code=400,
                detail="Status must be initiated, process, in delivery, delivered, or cancelled",
            )
        if current == target:
            return await self._read(order, show_prices)
        if current in {"delivered", "cancelled"}:
            raise HTTPException(status_code=409, detail="This order can no longer change status")
        if target == "delivered" and order.receipt_attachment_id is None:
            raise HTTPException(status_code=409, detail="Upload the receipt before completing this order")
        if target == "cancelled":
            await self._release_holds(order)
        if target == "delivered":
            if order.receipt_attachment_id is None:
                raise HTTPException(status_code=409, detail="Upload the receipt before completing this order")
            await self._apply_sources(order, sources or [])
            await self._consume_holds(order, actor)
            await self._open_invoice(order)
            await self._notify_dispatched(order, actor)
        order.status = target
        self.session.add(order)
        from app.api.routes.activity.activity_services import record_activity

        await record_activity(
            self.session,
            kind="sold_goods" if target == "delivered" else "dispatches",
            summary=f"Sales order marked {target.replace('_', ' ')}",
            ref_type="sales_order",
            ref_id=order.id,
            actor_id=actor.id,
            link="/sales",
        )
        await commit_or_conflict(self.session)
        return await self._read(order, show_prices)

    async def record_receipt(self, order_id: UUID, attachment_id: UUID, actor: User, *, show_prices: bool) -> SalesOrderRead:
        from app.api.routes.attachment.attachment_model import Attachment
        from app.api.routes.sales.sales_model import SalesOrder

        order = await get_or_404(self.session, SalesOrder, order_id)
        if canonical_status(order.status) in {"delivered", "cancelled"}:
            raise HTTPException(status_code=409, detail="This order can no longer change status")
        if not order.transport_mode:
            raise HTTPException(status_code=400, detail="Choose how this order will travel before the receipt")
        stored = await self.session.get(Attachment, attachment_id)
        if stored is None:
            raise HTTPException(status_code=400, detail="That file was not uploaded")
        order.receipt_attachment_id = stored.id
        self.session.add(order)
        await self.session.flush()
        return await self.set_status(order_id, "delivered", actor, show_prices=show_prices)

    async def _open_invoice(self, order) -> None:
        from app.api.routes.customer.customer_model import Customer
        from app.api.routes.invoice.invoice_model import Invoice
        from app.api.routes.invoice.invoice_services import InvoiceService
        from app.api.routes.product.product_model import Product
        from app.api.routes.sales.sales_model import SalesOrderLine
        from app.api.routes.settings.settings_model import CompanySettings

        existing = await self.session.scalar(select(Invoice).where(Invoice.sales_order_id == order.id))
        if existing is not None:
            return
        customer = await self.session.get(Customer, order.customer_id)
        company = await self.session.scalar(select(CompanySettings))
        if customer is None or company is None:
            return
        lines = list(
            await self.session.scalars(select(SalesOrderLine).where(SalesOrderLine.sales_order_id == order.id))
        )
        products = {}
        for line in lines:
            product = await self.session.get(Product, line.product_id)
            if product is not None:
                products[product.id] = product
        await InvoiceService(self.session).create_for_order(order, lines, customer, products, company)

    async def dispatch(self, order_id: UUID, actor: User, *, show_prices: bool) -> SalesOrderRead:
        return await self.set_status(order_id, "delivered", actor, show_prices=show_prices)

    async def _release_holds(self, order) -> None:
        from app.api.routes.inventory.inventory_services import InventoryService
        from app.api.routes.sales.sales_model import SalesOrderLine

        lines = list(
            await self.session.scalars(
                select(SalesOrderLine).where(SalesOrderLine.sales_order_id == order.id)
            )
        )
        inventory = InventoryService(self.session)
        for line in lines:
            if line.reservation_id is not None:
                await inventory.release(line.reservation_id)

    async def _apply_sources(self, order, sources: list) -> None:
        from app.api.routes.product.product_model import Product
        from app.api.routes.purchase_order.purchase_order_model import PurchaseOrder, PurchaseOrderLine
        from app.api.routes.sales.sales_model import SalesOrderLine

        chosen = {item.line_id: item.source_purchase_order_id for item in sources}
        lines = list(
            await self.session.scalars(select(SalesOrderLine).where(SalesOrderLine.sales_order_id == order.id))
        )
        for line in lines:
            product = await self.session.get(Product, line.product_id)
            if product is None or product.product_type != "purchased":
                continue
            source_id = chosen.get(line.id) or line.source_purchase_order_id
            if source_id is None:
                raise HTTPException(status_code=400, detail="Choose the purchase this traded item came from")
            purchase = await self.session.get(PurchaseOrder, source_id)
            if purchase is None or not purchase.stock_received:
                raise HTTPException(status_code=400, detail="Choose a received purchase order")
            match = await self.session.scalar(
                select(PurchaseOrderLine).where(
                    PurchaseOrderLine.purchase_order_id == purchase.id,
                    PurchaseOrderLine.product_id == line.product_id,
                )
            )
            if match is None:
                raise HTTPException(status_code=400, detail="That purchase does not include this product")
            line.source_purchase_order_id = purchase.id
            self.session.add(line)

    async def _consume_holds(self, order, actor: User) -> None:
        from app.api.routes.inventory.inventory_services import InventoryService
        from app.api.routes.sales.sales_model import SalesOrderLine

        lines = list(
            await self.session.scalars(
                select(SalesOrderLine).where(SalesOrderLine.sales_order_id == order.id)
            )
        )
        inventory = InventoryService(self.session)
        for line in lines:
            if line.reservation_id is None or line.held_quantity <= 0:
                continue
            await inventory.consume(
                line.reservation_id,
                line.held_quantity,
                user_id=actor.id,
                source_type="sales_order",
                source_id=order.id,
                note="Dispatched",
            )

    async def _notify_dispatched(self, order, actor: User) -> None:
        from app.api.routes.customer.customer_model import Customer
        from app.api.routes.notification.notification_services import notify, user_ids_with
        from app.api.security.permissions import MANAGE_SALES

        targets = await user_ids_with(self.session, MANAGE_SALES, exclude=actor.id)
        customer = await self.session.get(Customer, order.customer_id)
        name = customer.name if customer else "A customer"
        await notify(
            self.session,
            targets,
            title=f"{name} order was dispatched",
            body="The order left the plant.",
            kind="sales_dispatched",
            link="/sales",
            email=False,
        )

    async def _read(self, order, show_prices: bool) -> SalesOrderRead:
        from app.api.routes.customer.customer_model import Customer
        from app.api.routes.invoice.invoice_model import Invoice
        from app.api.routes.product.product_model import Product
        from app.api.routes.sales.sales_model import SalesOrderLine
        from app.api.routes.sales.sales_schemas import SalesOrderLineRead, SalesOrderRead

        from app.api.routes.user.user_model import User

        customer = await self.session.get(Customer, order.customer_id)
        packer = (
            await self.session.get(User, order.packaging_user_id) if order.packaging_user_id else None
        )
        packaging_name = (
            " ".join(part for part in (packer.first_name, packer.last_name) if part) if packer else None
        )
        lines = list(
            await self.session.scalars(
                select(SalesOrderLine).where(SalesOrderLine.sales_order_id == order.id)
            )
        )
        invoice = await self.session.scalar(select(Invoice).where(Invoice.sales_order_id == order.id))
        from app.api.routes.invoice.whatsapp_model import WhatsAppMessageLog

        whatsapp_log = None
        if invoice is not None:
            whatsapp_log = await self.session.scalar(
                select(WhatsAppMessageLog)
                .where(WhatsAppMessageLog.invoice_id == invoice.id)
                .order_by(WhatsAppMessageLog.created_at.desc())
            )
        rendered = []
        for line in lines:
            product = await self.session.get(Product, line.product_id)
            rendered.append(
                SalesOrderLineRead(
                    id=line.id,
                    product_id=line.product_id,
                    product_name=product.product_name if product else None,
                    product_type=product.product_type if product else None,
                    quantity=line.quantity,
                    held_quantity=line.held_quantity,
                    unit_price=line.unit_price if show_prices else None,
                    shortfall_choice=line.shortfall_choice,
                    custom_unit=line.custom_unit,
                    gst=line.gst,
                    source_purchase_order_id=line.source_purchase_order_id,
                )
            )
        built = SalesOrderRead(
            id=order.id,
            customer_id=order.customer_id,
            customer_name=customer.name if customer else None,
            notes=order.notes,
            status=canonical_status(order.status),
            packaging_user_id=order.packaging_user_id,
            packaging_name=packaging_name or None,
            delivery_charge=order.delivery_charge if show_prices else 0,
            dispatch_by=order.dispatch_by,
            turnaround_days=order.turnaround_days,
            gst_billing=order.gst_billing,
            customer_address=customer.address if customer else None,
            transport_mode=order.transport_mode,
            driver_name=order.driver_name,
            carrier_phone=order.carrier_phone,
            vehicle_plate=order.vehicle_plate,
            pickup_user_id=order.pickup_user_id,
            receipt_attachment_id=order.receipt_attachment_id,
            lines=rendered,
            invoice_id=invoice.id if invoice else None,
            invoice_has_pdf=bool(invoice and invoice.pdf_attachment_id),
            invoice_total=invoice.total_amount if invoice and show_prices else None,
            invoice_amount_paid=invoice.amount_paid if invoice and show_prices else None,
            last_whatsapp_status=whatsapp_log.status if whatsapp_log else None,
            last_whatsapp_sent_at=whatsapp_log.sent_at if whatsapp_log else None,
            updated_at=order.updated_at,
        )
        return (await self._with_flags([built]))[0]
