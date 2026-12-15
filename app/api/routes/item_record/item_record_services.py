from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.inventory.inventory_services import InventoryService, qty
from app.api.routes.item_record.item_record_schemas import (
    ItemBalanceRead,
    ItemCustomerRead,
    ItemEstimateRead,
    ItemHoldRead,
    ItemMoveRead,
    ItemOpenRead,
    ItemPriceRead,
    ItemRecordRead,
    ItemScrapRead,
    ItemSupplierRead,
)
from app.api.routes.product.product_model import MeasurementUnit, Product, ProductCategory
from app.api.routes.production.scrap_rule import department_percent
from app.api.routes.raw_material.raw_material_model import RawMaterial, RawMaterialCategory
from app.db.repository import get_or_404

IST = ZoneInfo("Asia/Kolkata")
_WINDOW = 90
_MONTH = 30
_TENTH = Decimal("0.1")


@dataclass
class _Item:
    column: str
    item_id: UUID
    name: str
    unit: str
    category: str
    kind: str
    show_customers: bool
    show_output: bool
    on_hand: Decimal
    available: Decimal
    held: Decimal
    minimum: Decimal
    in_use: bool
    catalog_price: Decimal | None
    usual_sell: Decimal | None
    show_prices: bool


async def material_record(
    session: AsyncSession, material_id: UUID, *, show_prices: bool
) -> ItemRecordRead:
    row = await get_or_404(session, RawMaterial, material_id)
    snapshot = await InventoryService(session).material_snapshot(row)
    unit = await session.get(MeasurementUnit, row.measurement_unit_id)
    category = await session.get(RawMaterialCategory, row.category_id) if row.category_id else None
    price = row.purchase_price if show_prices else None
    item = _Item(
        column="raw_material_id",
        item_id=row.id,
        name=row.name,
        unit=unit.name if unit else "—",
        category=category.name if category else "—",
        kind="material",
        show_customers=False,
        show_output=False,
        on_hand=snapshot["on_hand"],
        available=snapshot["available"],
        held=snapshot["held"],
        minimum=snapshot["minimum"],
        in_use="in_use" in snapshot["status"] or "being_manufactured" in snapshot["status"],
        catalog_price=price,
        usual_sell=None,
        show_prices=show_prices,
    )
    return await _record(session, item)


async def product_record(
    session: AsyncSession, product_id: UUID, *, show_prices: bool
) -> ItemRecordRead:
    row = await get_or_404(session, Product, product_id)
    snapshot = await InventoryService(session).stock_snapshot(row)
    unit = await session.get(MeasurementUnit, row.measurement_unit_id)
    category = await session.get(ProductCategory, row.category_id)
    made = row.product_type != "purchased"
    price = row.last_purchase_price if show_prices else None
    usual = row.sale_price_without_gst if show_prices else None
    item = _Item(
        column="product_id",
        item_id=row.id,
        name=row.product_name,
        unit=unit.name if unit else "—",
        category=category.name if category else "—",
        kind="product",
        show_customers=True,
        show_output=made,
        on_hand=snapshot["on_hand"],
        available=snapshot["available"],
        held=snapshot["held"],
        minimum=snapshot["minimum"],
        in_use="in_use" in snapshot["status"] or "being_manufactured" in snapshot["status"],
        catalog_price=price,
        usual_sell=usual,
        show_prices=show_prices,
    )
    return await _record(session, item)


async def _record(session: AsyncSession, item: _Item) -> ItemRecordRead:
    moves = await _moves(session, item.column, item.item_id)
    orders = _fold_orders(await _orders(session, item.column, item.item_id))
    usage = _usage(moves)
    counted = _counted(moves, item.on_hand)
    suppliers, deliveries, incoming = _supply(orders, item.show_prices)
    money = _money(orders, item)
    scrap = await _scrap(session, item)
    customers = await _customers(session, item) if item.show_customers else []
    made = await _units_made(session, item.item_id) if item.show_output else None
    pieces = await _pieces(session, item.item_id) if item.show_output else (None, None)
    return ItemRecordRead(
        id=item.item_id,
        name=item.name,
        unit=item.unit,
        category=item.category,
        kind=item.kind,
        show_customers=item.show_customers,
        show_output=item.show_output,
        on_hand=item.on_hand,
        available=item.available,
        held=item.held,
        minimum=item.minimum,
        short_by=_short(item.on_hand, item.minimum),
        in_use=item.in_use,
        holds=await _holds(session, item.column, item.item_id),
        recent_use=usage["recent"],
        prior_use=usage["prior"],
        days_since_move=counted["since"],
        days_at_zero=counted["zero_days"],
        estimate=_estimate(usage["daily"], item, suppliers["lead_days"], incoming),
        last_buy=money["last_buy"],
        average_buy=money["average_buy"],
        last_sell=await _last_sell(session, item),
        usual_sell=item.usual_sell,
        stock_value=money["stock_value"],
        gst_spent=money["gst_spent"],
        plain_spent=money["plain_spent"],
        prices=money["prices"],
        suppliers=suppliers["rows"],
        open_orders=deliveries["open_orders"],
        received_count=deliveries["received"],
        failed_count=deliveries["failed"],
        open_count=deliveries["open"],
        customers=customers,
        units_made=made,
        qty_in=usage["qty_in"],
        qty_out=usage["qty_out"],
        last_receipt=counted["last_receipt"],
        last_issue=counted["last_issue"],
        balances=counted["balances"],
        use_points=_use_points(moves),
        moves=[_move(row) for row in reversed(moves[-40:])],
        scrap=scrap["rows"],
        worst_department=scrap["worst"],
        good_pieces=pieces[0],
        pieces_started=pieces[1],
    )


def _estimate(
    daily: Decimal,
    item: _Item,
    lead_days: Decimal | None,
    on_order: Decimal,
) -> ItemEstimateRead:
    if daily <= 0:
        return ItemEstimateRead(note="No recent use.")
    cover = _tenth(item.on_hand / daily)
    if item.on_hand <= item.minimum:
        until = Decimal("0")
    else:
        until = _tenth((item.on_hand - item.minimum) / daily)
    buy = _buy_gap(daily, until, lead_days, item.available, on_order)
    return ItemEstimateRead(
        daily_use=_tenth(daily),
        days_of_supply=cover,
        days_to_minimum=until,
        lead_days=None if lead_days is None else _tenth(lead_days),
        buy_qty=buy,
    )


def _buy_gap(
    daily: Decimal,
    days_to_minimum: Decimal,
    lead_days: Decimal | None,
    available: Decimal,
    on_order: Decimal,
) -> Decimal | None:
    if lead_days is None or days_to_minimum >= lead_days:
        return None
    gap = daily * lead_days - available - on_order
    return qty(gap) if gap > 0 else Decimal("0")


def _usage(moves: list[dict]) -> dict:
    start = _days_ago(_WINDOW)
    month = _days_ago(_MONTH)
    earlier = _days_ago(_MONTH * 2)
    return {
        "daily": _used(moves, start, _now()) / Decimal(_WINDOW),
        "recent": _used(moves, month, _now()),
        "prior": _used(moves, earlier, month),
        "qty_in": _signed(moves, start, positive=True),
        "qty_out": _signed(moves, start, positive=False),
    }


def _used(moves: list[dict], start: datetime, end: datetime) -> Decimal:
    total = Decimal("0")
    for row in moves:
        moment = _aware(row["at"])
        if start <= moment < end and row["reason"] != "adjustment" and qty(row["quantity"]) < 0:
            total += -qty(row["quantity"])
    return qty(total)


def _signed(moves: list[dict], start: datetime, *, positive: bool) -> Decimal:
    total = Decimal("0")
    for row in moves:
        amount = qty(row["quantity"])
        if _aware(row["at"]) < start or row["reason"] == "adjustment":
            continue
        if positive and amount > 0:
            total += amount
        if not positive and amount < 0:
            total += -amount
    return qty(total)


def _use_points(moves: list[dict]) -> list[ItemBalanceRead]:
    start = _days_ago(_WINDOW)
    by_day: dict[date, Decimal] = {}
    for row in moves:
        moment = _aware(row["at"])
        amount = qty(row["quantity"])
        if moment < start or row["reason"] == "adjustment" or amount >= 0:
            continue
        day = moment.date()
        by_day[day] = by_day.get(day, Decimal("0")) + (-amount)
    points: list[ItemBalanceRead] = []
    day = start.date()
    last = _now().date()
    while day <= last:
        points.append(ItemBalanceRead(day=day, quantity=qty(by_day.get(day, Decimal("0")))))
        day += timedelta(days=1)
    return points


def _counted(moves: list[dict], on_hand: Decimal) -> dict:
    start = _days_ago(_WINDOW)
    window = [row for row in moves if _aware(row["at"]) >= start]
    balance = qty(on_hand) - sum((qty(row["quantity"]) for row in window), Decimal("0"))
    by_day: dict[date, list[dict]] = {}
    for row in window:
        by_day.setdefault(_aware(row["at"]).date(), []).append(row)
    zero_days = 0
    balances: list[ItemBalanceRead] = []
    day = start.date()
    last = _now().date()
    while day <= last:
        for row in by_day.get(day, []):
            balance = qty(balance + qty(row["quantity"]))
        if balance <= 0:
            zero_days += 1
        balances.append(ItemBalanceRead(day=day, quantity=balance))
        day += timedelta(days=1)
    return {
        "zero_days": zero_days,
        "balances": balances,
        "since": _days_since(moves),
        "last_receipt": _latest(moves, positive=True),
        "last_issue": _latest(moves, positive=False),
        "lead_ready": True,
    }


def _days_since(moves: list[dict]) -> int | None:
    if not moves:
        return None
    latest = max(_aware(row["at"]) for row in moves)
    return (_now().date() - latest.date()).days


def _latest(moves: list[dict], *, positive: bool) -> datetime | None:
    found: datetime | None = None
    for row in moves:
        amount = qty(row["quantity"])
        if row["reason"] == "adjustment":
            continue
        if positive and amount <= 0:
            continue
        if not positive and amount >= 0:
            continue
        moment = _aware(row["at"])
        if found is None or moment > found:
            found = moment
    return found


def _supply(orders: list[dict], show_prices: bool) -> tuple[dict, dict, Decimal]:
    received = failed = open_count = 0
    open_orders: list[ItemOpenRead] = []
    on_order = Decimal("0")
    buckets: dict[str, dict] = {}
    kept_orders = [order for order in orders if _outcome(order) != "cancelled"]
    total_qty = sum((order["quantity"] for order in kept_orders), Decimal("0"))
    leads: list[Decimal] = []
    for order in orders:
        outcome = _outcome(order)
        if outcome == "cancelled":
            continue
        if outcome == "received":
            received += 1
        elif outcome == "failed":
            failed += 1
        else:
            open_count += 1
            on_order += order["quantity"]
            open_orders.append(
                ItemOpenRead(at=order["at"], supplier=order["supplier"], quantity=order["quantity"])
            )
        lead = _lead(order)
        if lead is not None:
            leads.append(lead)
        bucket = buckets.setdefault(order["supplier"], _supplier_bucket())
        bucket["kept"] += 1
        bucket["qty"] += order["quantity"]
        if outcome == "received":
            bucket["received"] += 1
        if outcome == "failed":
            bucket["failed"] += 1
        if lead is not None:
            bucket["leads"].append(lead)
        if show_prices and (bucket["latest"] is None or order["at"] >= bucket["latest"]):
            bucket["price"] = order["price"]
            bucket["latest"] = order["at"]
    open_orders.sort(key=lambda row: row.at, reverse=True)
    rows = [
        ItemSupplierRead(
            name=name,
            price=bucket["price"],
            share=_share(bucket["qty"], total_qty),
            lead_days=_median(bucket["leads"]),
            received_share=_share(Decimal(bucket["received"]), Decimal(bucket["kept"])),
            failed_share=_share(Decimal(bucket["failed"]), Decimal(bucket["kept"])),
        )
        for name, bucket in sorted(buckets.items(), key=lambda item: item[1]["qty"], reverse=True)
    ]
    return (
        {"rows": rows, "lead_days": _median(leads)},
        {"received": received, "failed": failed, "open": open_count, "open_orders": open_orders},
        qty(on_order),
    )


def _money(orders: list[dict], item: _Item) -> dict:
    kept = [order for order in orders if _outcome(order) != "cancelled"]
    empty = {
        "last_buy": item.catalog_price,
        "average_buy": None,
        "stock_value": _stock_value(item.on_hand, item.catalog_price),
        "gst_spent": Decimal("0") if item.show_prices else None,
        "plain_spent": Decimal("0") if item.show_prices else None,
        "prices": [],
    }
    if not item.show_prices:
        return empty
    gst = sum((order["gst_spend"] for order in kept), Decimal("0"))
    plain = sum((order["plain_spend"] for order in kept), Decimal("0"))
    qty_sum = sum((order["quantity"] for order in kept), Decimal("0"))
    spend = sum((order["spend"] for order in kept), Decimal("0"))
    latest = max(kept, key=lambda order: order["at"]) if kept else None
    last = latest["price"] if latest is not None else item.catalog_price
    average = qty(spend / qty_sum) if qty_sum > 0 else None
    stock = (item.on_hand * last) if last is not None else None
    return {
        "last_buy": last,
        "average_buy": average,
        "stock_value": stock,
        "gst_spent": qty(gst),
        "plain_spent": qty(plain),
        "prices": [
            ItemPriceRead(at=order["at"], price=order["price"])
            for order in sorted(kept, key=lambda order: order["at"])
        ],
    }


def _fold_orders(rows: list[dict]) -> list[dict]:
    folded: dict[UUID, dict] = {}
    for row in rows:
        item = folded.get(row["id"])
        if item is None:
            item = {
                "id": row["id"],
                "at": _aware(row["created_at"]),
                "status": row["status"],
                "stock_received": bool(row["stock_received"]),
                "receipt_fail_reason": row["receipt_fail_reason"],
                "supplier": row["supplier"] or "—",
                "received_at": _aware(row["received_at"]) if row["received_at"] else None,
                "quantity": Decimal("0"),
                "spend": Decimal("0"),
                "gst_spend": Decimal("0"),
                "plain_spend": Decimal("0"),
            }
            folded[row["id"]] = item
        quantity = qty(row["quantity"])
        amount = quantity * qty(row["unit_price"])
        item["quantity"] += quantity
        item["spend"] += amount
        if row["gst"]:
            item["gst_spend"] += amount
        else:
            item["plain_spend"] += amount
    for item in folded.values():
        item["price"] = qty(item["spend"] / item["quantity"]) if item["quantity"] else Decimal("0")
    return list(folded.values())


def _supplier_bucket() -> dict:
    return {
        "qty": Decimal("0"),
        "price": None,
        "latest": None,
        "leads": [],
        "received": 0,
        "failed": 0,
        "kept": 0,
    }


def _stock_value(on_hand: Decimal, price: Decimal | None) -> Decimal | None:
    if price is None:
        return None
    return on_hand * price


def _scrap_bucket() -> dict:
    return {
        "scrap": Decimal("0"),
        "top": Decimal("-1"),
        "percent": department_percent(None, None),
    }


def _outcome(order: dict) -> str:
    if order["stock_received"]:
        return "received"
    if order["receipt_fail_reason"]:
        return "failed"
    if order["status"] == "cancelled":
        return "cancelled"
    return "open"


def _lead(order: dict) -> Decimal | None:
    if _outcome(order) != "received" or order["received_at"] is None:
        return None
    seconds = Decimal(str((order["received_at"] - order["at"]).total_seconds()))
    days = seconds / Decimal("86400")
    return _tenth(days if days > 0 else Decimal("0"))


def _scrap_rows(rows: list[dict]) -> dict:
    buckets: dict[str, dict] = {}
    for row in rows:
        name = row["department"] or "Unassigned"
        bucket = buckets.setdefault(name, _scrap_bucket())
        scrap = qty(row["scrap_qty"])
        bucket["scrap"] += scrap
        if scrap >= bucket["top"]:
            bucket["top"] = scrap
            bucket["percent"] = department_percent(row["stage_percent"], row["operation_percent"])
    listed = [
        ItemScrapRead(
            department=name,
            scrap_qty=qty(bucket["scrap"]),
            standard_percent=bucket["percent"],
        )
        for name, bucket in buckets.items()
        if bucket["scrap"] > 0
    ]
    listed.sort(key=lambda row: row.scrap_qty, reverse=True)
    worst = listed[0].department if listed else None
    return {"rows": listed, "worst": worst}


def _move(row: dict) -> ItemMoveRead:
    return ItemMoveRead(
        at=_aware(row["at"]),
        quantity=qty(row["quantity"]),
        reason=row["reason"],
        who=_person(row["first_name"], row["last_name"]),
        note=row["note"],
    )


def _short(on_hand: Decimal, minimum: Decimal) -> Decimal:
    gap = qty(minimum) - qty(on_hand)
    return gap if gap > 0 else Decimal("0")


def _share(part: Decimal, whole: Decimal) -> Decimal:
    if whole <= 0:
        return Decimal("0.0")
    return _tenth(part * Decimal("100") / whole)


def _median(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return _tenth(ordered[mid])
    return _tenth((ordered[mid - 1] + ordered[mid]) / 2)


def _tenth(value: Decimal) -> Decimal:
    return qty(value).quantize(_TENTH)


def _person(first: str | None, last: str | None) -> str:
    name = " ".join(part.strip() for part in (first, last) if part and part.strip())
    return name or "—"


def _now() -> datetime:
    return datetime.now(IST)


def _days_ago(days: int) -> datetime:
    start = _now().date() - timedelta(days=days - 1)
    return datetime(start.year, start.month, start.day, tzinfo=IST)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value.astimezone(IST)


_MOVE_SQL = {
    "raw_material_id": """
        SELECT m.created_at AS at, m.quantity, m.reason, m.note, u.first_name, u.last_name
        FROM inventory_movements m
        LEFT JOIN users u ON u.id = m.user_id
        WHERE m.raw_material_id = :item_id
        ORDER BY m.created_at
    """,
    "product_id": """
        SELECT m.created_at AS at, m.quantity, m.reason, m.note, u.first_name, u.last_name
        FROM inventory_movements m
        LEFT JOIN users u ON u.id = m.user_id
        WHERE m.product_id = :item_id
        ORDER BY m.created_at
    """,
}
_ORDER_SQL = {
    "raw_material_id": """
        SELECT o.id, o.created_at, o.status, o.stock_received, o.receipt_fail_reason,
               s.supplier_company_name AS supplier, l.quantity, l.unit_price, l.gst,
               (
                 SELECT min(m.created_at)
                 FROM inventory_movements m
                 WHERE m.source_type = 'purchase_order'
                   AND m.source_id = o.id
                   AND m.reason = 'purchase_receive'
                   AND m.raw_material_id = :item_id
               ) AS received_at
        FROM purchase_order_lines l
        JOIN purchase_orders o ON o.id = l.purchase_order_id
        LEFT JOIN suppliers s ON s.id = o.supplier_id
        WHERE l.raw_material_id = :item_id
    """,
    "product_id": """
        SELECT o.id, o.created_at, o.status, o.stock_received, o.receipt_fail_reason,
               s.supplier_company_name AS supplier, l.quantity, l.unit_price, l.gst,
               (
                 SELECT min(m.created_at)
                 FROM inventory_movements m
                 WHERE m.source_type = 'purchase_order'
                   AND m.source_id = o.id
                   AND m.reason = 'purchase_receive'
                   AND m.product_id = :item_id
               ) AS received_at
        FROM purchase_order_lines l
        JOIN purchase_orders o ON o.id = l.purchase_order_id
        LEFT JOIN suppliers s ON s.id = o.supplier_id
        WHERE l.product_id = :item_id
    """,
}
_HOLD_SQL = {
    "raw_material_id": """
        SELECT r.quantity AS quantity,
               coalesce(o.name, 'Unassigned') AS department,
               coalesce(p.product_name, 'Job') AS job_name,
               j.id AS job_id
        FROM stock_reservations r
        LEFT JOIN production_job_inputs i
          ON r.source_type = 'production_job_input' AND i.id = r.source_id
        LEFT JOIN production_jobs j ON j.id = i.job_id
        LEFT JOIN products p ON p.id = j.product_id
        LEFT JOIN operations o ON o.id = j.current_operation_id
        WHERE r.status = 'held' AND r.raw_material_id = :item_id
    """,
    "product_id": """
        SELECT r.quantity AS quantity,
               coalesce(o.name, 'Unassigned') AS department,
               coalesce(p.product_name, 'Job') AS job_name,
               j.id AS job_id
        FROM stock_reservations r
        LEFT JOIN production_job_inputs i
          ON r.source_type = 'production_job_input' AND i.id = r.source_id
        LEFT JOIN production_jobs j ON j.id = i.job_id
        LEFT JOIN products p ON p.id = j.product_id
        LEFT JOIN operations o ON o.id = j.current_operation_id
        WHERE r.status = 'held' AND r.product_id = :item_id
    """,
}


async def _moves(session: AsyncSession, column: str, item_id: UUID) -> list[dict]:
    rows = (await session.execute(text(_MOVE_SQL[column]), {"item_id": item_id})).mappings().all()
    return [dict(row) for row in rows]


async def _orders(session: AsyncSession, column: str, item_id: UUID) -> list[dict]:
    rows = (await session.execute(text(_ORDER_SQL[column]), {"item_id": item_id})).mappings().all()
    return [dict(row) for row in rows]


async def _holds(session: AsyncSession, column: str, item_id: UUID) -> list[ItemHoldRead]:
    rows = (await session.execute(text(_HOLD_SQL[column]), {"item_id": item_id})).mappings().all()
    return [
        ItemHoldRead(
            quantity=qty(row["quantity"]),
            department=row["department"],
            job_name=row["job_name"],
            job_id=row["job_id"],
        )
        for row in rows
    ]


async def _scrap(session: AsyncSession, item: _Item) -> dict:
    if item.column == "raw_material_id":
        sql = """
            SELECT o.name AS department,
                   o.default_scrap_percent AS operation_percent,
                   s.standard_scrap_percent AS stage_percent,
                   s.scrap_quantity AS scrap_qty
            FROM production_job_stages s
            JOIN production_jobs j ON j.id = s.job_id
            JOIN operations o ON o.id = s.operation_id
            WHERE j.id IN (
              SELECT job_id FROM production_job_inputs WHERE raw_material_id = :item_id
            )
        """
    else:
        sql = """
            SELECT o.name AS department,
                   o.default_scrap_percent AS operation_percent,
                   s.standard_scrap_percent AS stage_percent,
                   s.scrap_quantity AS scrap_qty
            FROM production_job_stages s
            JOIN production_jobs j ON j.id = s.job_id
            JOIN operations o ON o.id = s.operation_id
            WHERE j.product_id = :item_id
        """
    rows = (await session.execute(text(sql), {"item_id": item.item_id})).mappings().all()
    return _scrap_rows([dict(row) for row in rows])


async def _customers(session: AsyncSession, item: _Item) -> list[ItemCustomerRead]:
    rows = (
        await session.execute(
            text(
                """
                SELECT c.name AS name,
                       sum(l.quantity) AS quantity,
                       (array_agg(l.unit_price ORDER BY o.created_at DESC))[1] AS price
                FROM sales_order_lines l
                JOIN sales_orders o ON o.id = l.sales_order_id
                JOIN customers c ON c.id = o.customer_id
                WHERE l.product_id = :item_id
                  AND o.status IN ('delivered', 'dispatched')
                GROUP BY c.name
                ORDER BY sum(l.quantity) DESC
                LIMIT 8
                """
            ),
            {"item_id": item.item_id},
        )
    ).mappings().all()
    usual = item.usual_sell
    return [
        ItemCustomerRead(
            name=row["name"],
            quantity=qty(row["quantity"]),
            price=qty(row["price"]) if item.show_prices else None,
            usual_price=usual,
        )
        for row in rows
    ]


async def _last_sell(session: AsyncSession, item: _Item) -> Decimal | None:
    if not item.show_prices or not item.show_customers:
        return None
    row = (
        await session.execute(
            text(
                """
                SELECT l.unit_price AS price
                FROM sales_order_lines l
                JOIN sales_orders o ON o.id = l.sales_order_id
                WHERE l.product_id = :item_id
                  AND o.status IN ('delivered', 'dispatched')
                ORDER BY o.created_at DESC
                LIMIT 1
                """
            ),
            {"item_id": item.item_id},
        )
    ).mappings().first()
    return qty(row["price"]) if row is not None else None


async def _units_made(session: AsyncSession, product_id: UUID) -> Decimal:
    start = _days_ago(_WINDOW)
    value = (
        await session.execute(
            text(
                """
                SELECT coalesce(sum(quantity), 0) AS made
                FROM inventory_movements
                WHERE product_id = :item_id
                  AND source_type = 'production_job'
                  AND reason = 'production_output'
                  AND created_at >= :start
                """
            ),
            {"item_id": product_id, "start": start},
        )
    ).scalar_one()
    return qty(value or 0)


async def _pieces(session: AsyncSession, product_id: UUID) -> tuple[Decimal, Decimal]:
    row = (
        await session.execute(
            text(
                """
                SELECT coalesce(sum(produced_quantity), 0) AS good,
                       coalesce(sum(quantity), 0) AS started
                FROM production_jobs
                WHERE product_id = :item_id AND status <> 'cancelled'
                """
            ),
            {"item_id": product_id},
        )
    ).mappings().one()
    return qty(row["good"]), qty(row["started"])
