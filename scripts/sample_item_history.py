"""Write sample history for every raw material and every product.

Movements over the last 90 days sum to zero, so quantity on hand stays put.
A second run skips an item that already has a sample movement.
"""

import asyncio
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.inventory.inventory_model import InventoryMovement
from app.api.routes.production.production_model import ProductionJob, ProductionJobStage
from app.api.routes.purchase_order.purchase_order_model import PurchaseOrder, PurchaseOrderLine
from app.api.routes.sales.sales_model import SalesOrder, SalesOrderLine

NOTE = "Sample history"
CHUNK = Decimal("1.000")
IST = ZoneInfo("Asia/Kolkata")
OFFSETS = (75, 60, 45, 30, 18, 8)


def _at(now: datetime, days_ago: int) -> datetime:
    day = (now - timedelta(days=days_ago)).date()
    return datetime(day.year, day.month, day.day, 12, tzinfo=IST)


def _window_start(now: datetime) -> datetime:
    start = now - timedelta(days=89)
    return datetime(start.year, start.month, start.day, tzinfo=IST)


def _price(value: Decimal | None) -> Decimal:
    if value is None or value <= 0:
        return Decimal("100.00")
    return value


def _move(
    *,
    when: datetime,
    quantity: Decimal,
    reason: str,
    source_type: str,
    source_id: UUID | None,
    material_id: UUID | None,
    product_id: UUID | None,
) -> InventoryMovement:
    return InventoryMovement(
        raw_material_id=material_id,
        product_id=product_id,
        quantity=quantity,
        reason=reason,
        source_type=source_type,
        source_id=source_id,
        note=NOTE,
        created_at=when,
        updated_at=when,
    )


async def _one(session: AsyncSession, sql: str) -> UUID | None:
    return (await session.execute(text(sql))).scalar_one_or_none()


async def _ids(session: AsyncSession, sql: str, params: dict | None = None) -> set[UUID]:
    rows = await session.execute(text(sql), params or {})
    return {row[0] for row in rows if row[0] is not None}


async def _quantities(session: AsyncSession) -> dict[UUID, Decimal]:
    materials = await session.execute(text("SELECT id, quantity FROM raw_materials"))
    products = await session.execute(text("SELECT id, quantity FROM products"))
    found = {row[0]: row[1] for row in materials}
    found.update({row[0]: row[1] for row in products})
    return found


def _pairs(
    *,
    now: datetime,
    material_id: UUID | None,
    product_id: UUID | None,
    receipt_id: UUID | None,
) -> list[InventoryMovement]:
    rows: list[InventoryMovement] = []
    for index, days in enumerate(OFFSETS):
        received = _at(now, days)
        used = _at(now, days - 1)
        if index == 0 and receipt_id is not None:
            rows.append(_move(
                when=received,
                quantity=CHUNK,
                reason="purchase_receive",
                source_type="purchase_order",
                source_id=receipt_id,
                material_id=material_id,
                product_id=product_id,
            ))
        else:
            rows.append(_move(
                when=received,
                quantity=CHUNK,
                reason="sample_in",
                source_type="sample",
                source_id=None,
                material_id=material_id,
                product_id=product_id,
            ))
        rows.append(_move(
            when=used,
            quantity=-CHUNK,
            reason="consume",
            source_type="sample",
            source_id=None,
            material_id=material_id,
            product_id=product_id,
        ))
    return rows


def _order(
    *,
    supplier_id: UUID,
    when: datetime,
    received: bool,
) -> PurchaseOrder:
    return PurchaseOrder(
        supplier_id=supplier_id,
        notes=NOTE,
        status="received" if received else "draft",
        stock_received=received,
        created_at=when,
        updated_at=when,
    )


def _line(
    *,
    order_id: UUID,
    when: datetime,
    price: Decimal,
    gst: bool,
    gst_percent: int,
    material_id: UUID | None,
    product_id: UUID | None,
    unit_id: UUID | None,
) -> PurchaseOrderLine:
    return PurchaseOrderLine(
        purchase_order_id=order_id,
        raw_material_id=material_id,
        product_id=product_id,
        quantity=CHUNK,
        unit_price=price,
        gst=gst,
        gst_percent=gst_percent if gst else 0,
        measurement_unit_id=unit_id,
        created_at=when,
        updated_at=when,
    )


async def _received_order(
    session: AsyncSession,
    *,
    supplier_id: UUID,
    when: datetime,
    price: Decimal,
    material_id: UUID | None,
    product_id: UUID | None,
    unit_id: UUID | None,
    gst_percent: int,
) -> UUID:
    order = _order(supplier_id=supplier_id, when=when, received=True)
    session.add(order)
    await session.flush()
    session.add(_line(
        order_id=order.id,
        when=when,
        price=price,
        gst=True,
        gst_percent=gst_percent,
        material_id=material_id,
        product_id=product_id,
        unit_id=unit_id,
    ))
    return order.id


async def _open_order(
    session: AsyncSession,
    *,
    supplier_id: UUID,
    when: datetime,
    price: Decimal,
    material_id: UUID | None,
    product_id: UUID | None,
    unit_id: UUID | None,
) -> None:
    order = _order(supplier_id=supplier_id, when=when, received=False)
    session.add(order)
    await session.flush()
    session.add(_line(
        order_id=order.id,
        when=when,
        price=price,
        gst=False,
        gst_percent=0,
        material_id=material_id,
        product_id=product_id,
        unit_id=unit_id,
    ))


async def _sale(
    session: AsyncSession,
    *,
    customer_id: UUID,
    product_id: UUID,
    when: datetime,
    price: Decimal,
    gst: bool,
) -> None:
    order = SalesOrder(
        customer_id=customer_id,
        notes=NOTE,
        status="delivered",
        gst_billing=gst,
        created_at=when,
        updated_at=when,
    )
    session.add(order)
    await session.flush()
    session.add(SalesOrderLine(
        sales_order_id=order.id,
        product_id=product_id,
        quantity=CHUNK,
        unit_price=price,
        gst=gst,
        created_at=when,
        updated_at=when,
    ))


async def _scrap_job(
    session: AsyncSession,
    *,
    product_id: UUID,
    operation_id: UUID,
    when: datetime,
) -> None:
    job = ProductionJob(
        product_id=product_id,
        current_operation_id=operation_id,
        notes=NOTE,
        quantity=Decimal("10"),
        produced_quantity=Decimal("9"),
        status="completed",
        source="sample",
        started_at=when,
        completed_at=when,
        created_at=when,
        updated_at=when,
    )
    session.add(job)
    await session.flush()
    session.add(ProductionJobStage(
        job_id=job.id,
        operation_id=operation_id,
        position=1,
        status="completed",
        notes=NOTE,
        good_quantity=Decimal("9"),
        scrap_quantity=Decimal("1"),
        started_at=when,
        completed_at=when,
        created_at=when,
        updated_at=when,
    ))


async def _seed_one(
    session: AsyncSession,
    *,
    now: datetime,
    material_id: UUID | None,
    product_id: UUID | None,
    supplier_id: UUID | None,
    unit_id: UUID | None,
    buy_price: Decimal,
    gst_percent: int,
    needs_purchase: bool,
    customer_id: UUID | None = None,
    sale_price: Decimal | None = None,
    sale_gst: bool = False,
    needs_sale: bool = False,
    operation_id: UUID | None = None,
    needs_scrap: bool = False,
) -> None:
    receipt_id = None
    ordered_at = _at(now, OFFSETS[0]) - timedelta(days=5)
    if needs_purchase and supplier_id is not None:
        receipt_id = await _received_order(
            session,
            supplier_id=supplier_id,
            when=ordered_at,
            price=buy_price,
            material_id=material_id,
            product_id=product_id,
            unit_id=unit_id,
            gst_percent=gst_percent,
        )
    for row in _pairs(
        now=now,
        material_id=material_id,
        product_id=product_id,
        receipt_id=receipt_id,
    ):
        session.add(row)
    if needs_purchase and supplier_id is not None:
        await _open_order(
            session,
            supplier_id=supplier_id,
            when=_at(now, 10),
            price=buy_price,
            material_id=material_id,
            product_id=product_id,
            unit_id=unit_id,
        )
    if needs_sale and customer_id is not None and product_id is not None:
        await _sale(
            session,
            customer_id=customer_id,
            product_id=product_id,
            when=_at(now, 20),
            price=_price(sale_price),
            gst=sale_gst,
        )
    if needs_scrap and operation_id is not None and product_id is not None:
        await _scrap_job(
            session,
            product_id=product_id,
            operation_id=operation_id,
            when=_at(now, 25),
        )


async def load(session: AsyncSession) -> None:
    now = datetime.now(IST)
    start = _window_start(now)
    before = await _quantities(session)
    supplier_id = await _one(session, "SELECT id FROM suppliers LIMIT 1")
    customer_id = await _one(session, "SELECT id FROM customers LIMIT 1")
    operation_id = await _one(session, "SELECT id FROM operations LIMIT 1")
    sampled = await _ids(
        session,
        """
        SELECT raw_material_id FROM inventory_movements
        WHERE source_type = 'sample' AND raw_material_id IS NOT NULL
        UNION
        SELECT product_id FROM inventory_movements
        WHERE source_type = 'sample' AND product_id IS NOT NULL
        """,
    )
    bought = await _ids(
        session,
        """
        SELECT COALESCE(l.raw_material_id, l.product_id)
        FROM purchase_order_lines l
        JOIN purchase_orders o ON o.id = l.purchase_order_id
        WHERE o.status <> 'cancelled' AND o.created_at >= :start
        """,
        {"start": start},
    )
    sold = await _ids(
        session,
        """
        SELECT l.product_id
        FROM sales_order_lines l
        JOIN sales_orders o ON o.id = l.sales_order_id
        WHERE o.status IN ('delivered', 'dispatched') AND o.created_at >= :start
        """,
        {"start": start},
    )
    scrapped = await _ids(
        session,
        """
        SELECT j.product_id
        FROM production_job_stages s
        JOIN production_jobs j ON j.id = s.job_id
        WHERE s.scrap_quantity > 0
        """,
    )
    materials = (
        await session.execute(text(
            """
            SELECT id, purchase_price, supplier_id, measurement_unit_id
            FROM raw_materials
            """
        ))
    ).mappings().all()
    products = (
        await session.execute(text(
            """
            SELECT id, product_type, sale_price_without_gst, last_purchase_price,
                   gst, gst_percent, measurement_unit_id
            FROM products
            """
        ))
    ).mappings().all()
    written = 0
    for row in materials:
        if row["id"] in sampled:
            continue
        await _seed_one(
            session,
            now=now,
            material_id=row["id"],
            product_id=None,
            supplier_id=row["supplier_id"] or supplier_id,
            unit_id=row["measurement_unit_id"],
            buy_price=_price(row["purchase_price"]),
            gst_percent=18,
            needs_purchase=row["id"] not in bought,
        )
        written += 1
    for row in products:
        if row["id"] in sampled:
            continue
        made = row["product_type"] != "purchased"
        await _seed_one(
            session,
            now=now,
            material_id=None,
            product_id=row["id"],
            supplier_id=supplier_id,
            unit_id=row["measurement_unit_id"],
            buy_price=_price(row["last_purchase_price"]),
            gst_percent=int(row["gst_percent"] or 0) or 18,
            needs_purchase=row["id"] not in bought,
            customer_id=customer_id,
            sale_price=row["sale_price_without_gst"],
            sale_gst=bool(row["gst"]),
            needs_sale=row["id"] not in sold,
            operation_id=operation_id,
            needs_scrap=made and row["id"] not in scrapped,
        )
        written += 1
    await session.flush()
    after = await _quantities(session)
    if before != after:
        await session.rollback()
        raise SystemExit("Sample history changed a quantity. Nothing was saved.")
    await session.commit()
    print(f"Sample history written for {written} items. On-hand quantities are unchanged.")


def main() -> None:
    asyncio.run(_main())


async def _main() -> None:
    from app.db.model_registry import import_models
    from app.db.postgress_session import PostgresSession

    import_models()
    pg = PostgresSession()
    try:
        async with pg._sessionmaker() as session:
            await load(session)
    finally:
        await pg._engine.dispose()


if __name__ == "__main__":
    main()
