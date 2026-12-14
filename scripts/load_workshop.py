"""Load a believable workshop month into the running database.

Skips itself when the Kaveri thali is already there. Does not email anyone.
"""

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.api.routes.customer.customer_model import Customer
from app.api.routes.department.department_model import (
    DepartmentWorker,
    FloorDay,
    WorkerDepartmentHistory,
    WorkerMonthPay,
)
from app.api.routes.floor.floor_model import FloorEntry, FloorEntryWorker
from app.api.routes.invoice.invoice_model import Invoice, InvoiceLine, Payment
from app.api.routes.machine.machine_model import Machine
from app.api.routes.notification.notification_model import Notification
from app.api.routes.operation.operation_model import Operation
from app.api.routes.product.product_model import (
    MeasurementUnit,
    Product,
    ProductCategory,
    ProductComponent,
    ProductRouteStep,
)
from app.api.routes.production.production_model import (
    ProductionJob,
    ProductionJobInput,
    ProductionJobStage,
    StageSend,
)
from app.api.routes.purchase_order.purchase_order_model import (
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseRequest,
)
from app.api.routes.raw_material.raw_material_model import RawMaterial, RawMaterialCategory
from app.api.routes.sales.sales_model import Sale, SalesOrder, SalesOrderLine, SalesProgress
from app.api.routes.supplier.supplier_model import Supplier
from app.api.routes.user.user_model import Role, User
from app.db.postgress_session import PostgresSession

KOLKATA = ZoneInfo("Asia/Kolkata")
MARKER = "KV-THALI-12"
TODAY = date(2026, 12, 12)


def stamp(day: date, hour: int = 10) -> datetime:
    return datetime(day.year, day.month, day.day, hour, 15, tzinfo=KOLKATA)


def days_back(start: date, count: int) -> list[date]:
    return [start + timedelta(days=offset) for offset in range(count)]


async def unit_id(session, name: str) -> MeasurementUnit:
    found = await session.scalar(select(MeasurementUnit).where(MeasurementUnit.name.ilike(name)))
    if found is None:
        raise SystemExit(f"Missing unit {name}")
    return found


async def category_id(session, name: str) -> ProductCategory:
    found = await session.scalar(select(ProductCategory).where(ProductCategory.name == name))
    if found is not None:
        return found
    row = ProductCategory(name=name)
    session.add(row)
    await session.flush()
    return row


async def material_category(session, name: str) -> RawMaterialCategory:
    found = await session.scalar(select(RawMaterialCategory).where(RawMaterialCategory.name == name))
    if found is not None:
        return found
    row = RawMaterialCategory(name=name)
    session.add(row)
    await session.flush()
    return row


def product_row(name, sku, qty, unit, category, price, gst, gst_percent, kind, alert, hsn) -> Product:
    return Product(
        product_name=name,
        sku_number=sku,
        quantity=Decimal(qty),
        gst=gst,
        product_type=kind,
        hsn_code=hsn,
        measurement_unit_id=unit,
        sale_price_without_gst=Decimal(price),
        last_purchase_price=Decimal(price) * Decimal("0.62"),
        gst_percent=gst_percent,
        category_id=category,
        alert_quantity=Decimal(alert),
        quantity_per_bundle=6 if kind == "manufactured" else 1,
        make_days=5,
        buy_days=4,
        ship_days=2,
        buffer_days=1,
        description="Kaveri workshop lot",
    )


async def load(session) -> None:
    if await session.scalar(select(Product).where(Product.sku_number == MARKER)):
        print("Kaveri workshop records are already loaded.")
        return

    operations = {row.name.lower(): row for row in await session.scalars(select(Operation))}
    needed = ["cutting", "shaping", "assembly", "polishing", "coloring", "packaging"]
    missing = [name for name in needed if name not in operations]
    if missing:
        raise SystemExit(f"Missing departments: {', '.join(missing)}")

    actor = await session.scalar(
        select(User).join(Role, Role.id == User.role_id).where(Role.role_name == "super_admin")
    )
    if actor is None:
        raise SystemExit("No user to attach the records to.")

    piece = await unit_id(session, "piece")
    kilo = await unit_id(session, "Kilogram")
    litre = await unit_id(session, "liter")
    puja = await category_id(session, "Puja brass")
    sheet_goods = await category_id(session, "Sheet goods")
    metal = await material_category(session, "Mill metal")
    finish = await material_category(session, "Finish stores")

    suppliers = {
        "ghatsheel": Supplier(
            supplier_company_name="Ghatsheel Metals",
            contact_person_name="Prasad Naik",
            phone="9822044118",
            email="desk@ghatsheel-metals.example",
            is_gst=True,
            gst_number="27AABCG1234M1Z5",
            address="Plot 14, MIDC Palghar",
            state="Maharashtra",
            payment_terms="15 days",
            supply_kind="materials",
        ),
        "westcoast": Supplier(
            supplier_company_name="Westcoast Polish Works",
            contact_person_name="Dilip Sawant",
            phone="9819762204",
            email="jobs@westcoast-polish.example",
            is_gst=True,
            gst_number="27AABCW7781P1Z2",
            address="Lane 3, Wagle Estate, Thane",
            state="Maharashtra",
            payment_terms="On delivery",
            supply_kind="both",
        ),
        "coral": Supplier(
            supplier_company_name="Coral Pigment House",
            contact_person_name="Heena Kapadia",
            phone="9898233107",
            email="orders@coral-pigment.example",
            is_gst=True,
            gst_number="24AABCC5520Q1Z8",
            address="Ring Road, Surat",
            state="Gujarat",
            payment_terms="Advance",
            supply_kind="materials",
        ),
    }
    for row in suppliers.values():
        session.add(row)
    await session.flush()

    materials = {
        "cr": RawMaterial(
            name="CR sheet 0.8 mm",
            quantity=Decimal("420"),
            alert_quantity=Decimal("80"),
            measurement_unit_id=kilo.id,
            price=Decimal("92"),
            purchase_price=Decimal("86"),
            kind="sheet",
            stock_group="core",
            category_id=metal.id,
            supplier_id=suppliers["ghatsheel"].id,
            thickness="0.8 mm",
            grade="CRCA",
            size="1250 x 2500",
            description="Daily cutting stock",
        ),
        "brass": RawMaterial(
            name="Brass sheet 22 gauge",
            quantity=Decimal("18"),
            alert_quantity=Decimal("40"),
            measurement_unit_id=kilo.id,
            price=Decimal("640"),
            purchase_price=Decimal("610"),
            kind="sheet",
            stock_group="core",
            category_id=metal.id,
            supplier_id=suppliers["ghatsheel"].id,
            thickness="22 gauge",
            grade="70/30",
            size="4 x 8 ft",
            description="Below the reorder line",
        ),
        "rivet": RawMaterial(
            name="Copper rivet 3 mm",
            quantity=Decimal("2400"),
            alert_quantity=Decimal("500"),
            measurement_unit_id=piece.id,
            price=Decimal("1.40"),
            purchase_price=Decimal("1.10"),
            kind="other",
            stock_group="core",
            category_id=metal.id,
            supplier_id=suppliers["ghatsheel"].id,
        ),
        "lacquer": RawMaterial(
            name="Clear lacquer",
            quantity=Decimal("6"),
            alert_quantity=Decimal("4"),
            measurement_unit_id=litre.id,
            price=Decimal("280"),
            purchase_price=Decimal("240"),
            kind="polish",
            stock_group="core",
            category_id=finish.id,
            supplier_id=suppliers["westcoast"].id,
        ),
        "powder": RawMaterial(
            name="Matte black powder",
            quantity=Decimal("1.2"),
            alert_quantity=Decimal("8"),
            measurement_unit_id=kilo.id,
            price=Decimal("460"),
            purchase_price=Decimal("420"),
            kind="color",
            stock_group="core",
            category_id=finish.id,
            supplier_id=suppliers["coral"].id,
            description="The booth ran through the drum",
        ),
        "jute": RawMaterial(
            name="Jute sleeve",
            quantity=Decimal("30"),
            alert_quantity=Decimal("80"),
            measurement_unit_id=piece.id,
            price=Decimal("12"),
            purchase_price=Decimal("9"),
            kind="other",
            stock_group="other",
            category_id=finish.id,
            description="Packing ran short before the Pune dispatch",
        ),
    }
    for row in materials.values():
        session.add(row)
    await session.flush()
    remnant = RawMaterial(
        name="CR offcut 0.8 mm",
        quantity=Decimal("22"),
        alert_quantity=Decimal("0"),
        measurement_unit_id=kilo.id,
        price=Decimal("40"),
        purchase_price=Decimal("0"),
        kind="sheet",
        stock_group="other",
        category_id=metal.id,
        thickness="0.8 mm",
        grade="CRCA",
        size="offcut",
        parent_raw_material_id=materials["cr"].id,
        is_remnant=True,
        description="Usable offcuts from the thali blanks",
    )
    session.add(remnant)

    goods = {
        "thali": product_row("Kansa thali 12 inch", MARKER, "48", piece.id, puja.id, "890", True, 12, "manufactured", "20", "7418"),
        "loti": product_row("Hammered loti", "KV-LOTI-08", "16", piece.id, puja.id, "420", True, 12, "manufactured", "12", "7418"),
        "diya": product_row("Three-wick diya stand", "KV-DIYA-03", "4", piece.id, puja.id, "260", True, 12, "manufactured", "15", "7418"),
        "jali": product_row("Window jali panel", "KV-JALI-24", "9", piece.id, sheet_goods.id, "1450", True, 18, "manufactured", "6", "7308"),
        "spoon": product_row("Brass aarti spoon", "KV-SPOON-01", "80", piece.id, puja.id, "95", False, 0, "manufactured", "24", "7418"),
        "tray": product_row("Powder-coated tray", "KV-TRAY-18", "2", piece.id, sheet_goods.id, "760", True, 18, "manufactured", "10", "7323"),
        "bell": product_row("Temple bell, small", "KV-BELL-05", "36", piece.id, puja.id, "180", True, 12, "both", "10", "8306"),
        "lamp": product_row("Brass oil lamp", "KV-LAMP-07", "11", piece.id, puja.id, "340", True, 12, "manufactured", "8", "9405"),
        "bought": product_row("Bought cotton wick bundle", "KV-WICK-50", "3", piece.id, puja.id, "40", False, 0, "purchased", "20", "5607"),
    }
    for row in goods.values():
        session.add(row)
    await session.flush()

    route = ["cutting", "shaping", "assembly", "polishing", "coloring", "packaging"]
    scrap_on = {"shaping": Decimal("6"), "polishing": Decimal("4")}
    for position, name in enumerate(route):
        session.add(
            ProductRouteStep(
                product_id=goods["thali"].id,
                operation_id=operations[name].id,
                position=position,
                allows_send_out=name in {"polishing", "coloring"},
                standard_scrap_percent=scrap_on.get(name),
            )
        )
    session.add(
        ProductComponent(
            product_id=goods["thali"].id,
            component_raw_material_id=materials["brass"].id,
            quantity_per_unit=Decimal("0.35"),
            position=0,
        )
    )
    session.add(
        ProductComponent(
            product_id=goods["jali"].id,
            component_raw_material_id=materials["cr"].id,
            quantity_per_unit=Decimal("1.8"),
            position=0,
        )
    )
    for position, name in enumerate(["cutting", "shaping", "polishing"]):
        session.add(
            ProductRouteStep(
                product_id=goods["jali"].id,
                operation_id=operations[name].id,
                position=position,
                allows_send_out=name in {"polishing", "coloring"},
            )
        )
    session.add(
        ProductRouteStep(
            product_id=goods["spoon"].id,
            operation_id=operations["packaging"].id,
            position=0,
        )
    )
    session.add(
        ProductComponent(
            product_id=goods["tray"].id,
            component_raw_material_id=materials["powder"].id,
            quantity_per_unit=Decimal("0.15"),
            position=0,
        )
    )
    session.add(
        ProductComponent(
            product_id=goods["spoon"].id,
            component_raw_material_id=materials["rivet"].id,
            quantity_per_unit=Decimal("2"),
            position=0,
        )
    )

    people = {}
    roster = [
        ("cutting", "Meera Kulkarni", "permanent", "650", "9822116704"),
        ("cutting", "Arjun Deshpande", "permanent", "700", "9822116705"),
        ("shaping", "Leela Pawar", "permanent", "720", "9822116711"),
        ("assembly", "Nitin Bhosale", "permanent", "680", "9822116720"),
        ("polishing", "Savita Ghorpade", "permanent", "750", "9822116733"),
        ("coloring", "Imran Shaikh", "temporary", "800", "9822116744"),
        ("packaging", "Kavita More", "permanent", "600", "9822116755"),
        ("shaping", "Ramesh Jadhav", "temporary", "550", "9822116766"),
    ]
    for department, name, employment, wage, phone in roster:
        worker = DepartmentWorker(
            operation_id=operations[department].id,
            name=name,
            phone=phone,
            employment_type=employment,
            wage_kind="daily",
            wage_amount=Decimal(wage),
            address="Workshop quarters, Palghar",
            emergency_contact_name="Workshop office",
            emergency_contact_phone="9822001100",
        )
        session.add(worker)
        await session.flush()
        session.add(
            WorkerDepartmentHistory(
                worker_id=worker.id,
                operation_id=operations[department].id,
                started_on=date(2026, 6, 1),
            )
        )
        people[name] = worker
        for offset in range(1, 12):
            status = "present"
            if name == "Leela Pawar" and offset == 7:
                status = "absent"
            if name == "Imran Shaikh" and offset == 4:
                status = "half"
            session.add(FloorDay(worker_id=worker.id, work_date=date(2026, 12, offset), status=status))
        session.add(
            WorkerMonthPay(worker_id=worker.id, year=2026, month=11, already_given=Decimal("8400"))
        )

    lathe = Machine(
        name="Buffing lathe 2",
        operation_id=operations["polishing"].id,
        status="down",
        note="Belt slipped on the morning lot of thalis",
    )
    session.add(lathe)
    await session.flush()

    await add_floor(session, operations, people, goods, materials, actor.id)
    jobs = await add_jobs(session, operations, people, goods, materials, actor, lathe)
    await add_purchases(session, suppliers, materials, goods, actor.id)
    await add_sales(session, goods, actor.id)
    admins = list(
        await session.scalars(
            select(User.id).join(Role, Role.id == User.role_id).where(Role.role_name == "super_admin")
        )
    )
    await add_notices(session, admins or [actor.id], jobs)
    await session.commit()
    print("Loaded the Kaveri workshop records.")


async def add_floor(session, operations, people, goods, materials, actor_id) -> None:
    stories = [
        ("cutting", "Meera Kulkarni", goods["jali"], "piece", materials["cr"], "kg", 14, 0, date(2026, 12, 2)),
        ("shaping", "Leela Pawar", goods["thali"], "piece", materials["brass"], "kg", 8, 1, date(2026, 12, 3)),
        ("assembly", "Nitin Bhosale", goods["lamp"], "piece", None, None, 6, 0, date(2026, 12, 4)),
        ("polishing", "Savita Ghorpade", goods["thali"], "piece", materials["lacquer"], "L", 5, 2, date(2026, 12, 5)),
        ("coloring", "Imran Shaikh", goods["tray"], "piece", materials["powder"], "kg", 1, 0, date(2026, 12, 6)),
        ("packaging", "Kavita More", goods["spoon"], "piece", materials["jute"], "piece", 10, 0, date(2026, 12, 8)),
    ]
    for department, person, good, unit, used, used_unit, made, scrap, start in stories:
        for offset, day in enumerate(days_back(start, 4)):
            entry = FloorEntry(
                entry_date=day,
                operation_id=operations[department].id,
                output_product_id=good.id,
                output_name=good.product_name,
                output_quantity=Decimal(made + offset),
                output_unit=unit,
                input_raw_material_id=None if used is None else used.id,
                input_name=None if used is None else used.name,
                input_quantity=None if used is None else Decimal("2.5"),
                input_unit=used_unit,
                scrap_quantity=Decimal(scrap),
                scrap_unit=unit if scrap else None,
                notes="Morning lot" if offset == 0 else None,
                created_by_user_id=actor_id,
                created_at=stamp(day, 11),
            )
            session.add(entry)
            await session.flush()
            worker = people[person]
            session.add(
                FloorEntryWorker(entry_id=entry.id, worker_id=worker.id, worker_name=worker.name)
            )
    november = [
        ("cutting", "Arjun Deshpande", goods["jali"], 10, 0),
        ("shaping", "Ramesh Jadhav", goods["thali"], 6, 0),
        ("polishing", "Savita Ghorpade", goods["thali"], 8, 1),
        ("coloring", "Imran Shaikh", goods["tray"], 12, 0),
        ("assembly", "Nitin Bhosale", goods["lamp"], 5, 0),
        ("packaging", "Kavita More", goods["spoon"], 12, 0),
    ]
    for department, person, good, made, scrap in november:
        for offset in (2, 9, 16, 23):
            day = date(2026, 11, offset)
            entry = FloorEntry(
                entry_date=day,
                operation_id=operations[department].id,
                output_product_id=good.id,
                output_name=good.product_name,
                output_quantity=Decimal(made),
                output_unit="piece",
                scrap_quantity=Decimal(scrap),
                scrap_unit="piece" if scrap else None,
                created_by_user_id=actor_id,
                created_at=stamp(day, 16),
            )
            session.add(entry)
            await session.flush()
            worker = people[person]
            session.add(
                FloorEntryWorker(entry_id=entry.id, worker_id=worker.id, worker_name=worker.name)
            )


async def add_jobs(session, operations, people, goods, materials, actor, lathe) -> dict:
    route = ["cutting", "shaping", "assembly", "polishing", "coloring", "packaging"]

    async def job(name_key, status, current, quantity, due, minutes, reason=None, flow=None, started=None):
        opened = started or date(2026, 12, 4)
        row = ProductionJob(
            product_id=goods[name_key].id,
            current_operation_id=operations[current].id,
            quantity=Decimal(quantity),
            status=status,
            estimated_minutes=minutes,
            due_at=None if due is None else stamp(due, 18),
            started_at=None if status == "pending" else stamp(opened, 9),
            completed_at=stamp(date(2026, 11, 28), 17) if status == "completed" else None,
            produced_quantity=Decimal(quantity) if status == "completed" else Decimal("0"),
            source="manual",
            created_by_user_id=actor.id,
            cancellation_reason=reason,
            notes="Kaveri order book",
            operation_flow=flow or {},
            created_at=stamp(opened, 9),
        )
        session.add(row)
        await session.flush()
        active_at = route.index(current)
        for position, name in enumerate(route):
            if status == "cancelled":
                stage_status = "pending"
            elif status == "completed":
                stage_status = "done"
            elif position < active_at:
                stage_status = "done"
            elif position == active_at and status != "pending":
                stage_status = "active"
            else:
                stage_status = "pending"
            session.add(
                ProductionJobStage(
                    job_id=row.id,
                    operation_id=operations[name].id,
                    position=position,
                    status=stage_status,
                    started_at=stamp(date(2026, 12, 4 + min(position, 6)), 9) if stage_status != "pending" else None,
                    completed_at=stamp(date(2026, 12, 5 + min(position, 5)), 17) if stage_status == "done" else None,
                    good_quantity=Decimal(quantity) if stage_status == "done" else Decimal("0"),
                    allows_send_out=name in {"polishing", "coloring"},
                    standard_scrap_percent=Decimal("6") if name == "shaping" else None,
                )
            )
        session.add(
            ProductionJobInput(
                job_id=row.id,
                raw_material_id=materials["brass"].id,
                planned_quantity=Decimal(quantity) * Decimal("0.35"),
                taken_quantity=Decimal("4"),
            )
        )
        return row

    overdue = await job(
        "thali",
        "in_progress",
        "polishing",
        "40",
        date(2026, 12, 8),
        2400,
        flow={"deadline_set": True, "reminders": {"deadline": stamp(TODAY, 9).isoformat()}},
    )
    stages = list(
        await session.scalars(select(ProductionJobStage).where(ProductionJobStage.job_id == overdue.id))
    )
    polish = next(stage for stage in stages if stage.operation_id == operations["polishing"].id)
    polish.problem_reason = "machine down"
    polish.problem_note = "Buffing lathe 2 stopped mid-lot. Twelve thalis are waiting."
    polish.problem_opened_at = stamp(date(2026, 12, 11), 11)
    polish.problem_machine_id = lathe.id
    polish.worker_id = people["Savita Ghorpade"].id
    polish.worker_name = "Savita Ghorpade"
    polish.scrap_quantity = Decimal("6")
    session.add(polish)
    session.add(
        StageSend(
            stage_id=polish.id,
            job_id=overdue.id,
            supplier_id=(await session.scalar(select(Supplier).where(Supplier.supplier_company_name == "Westcoast Polish Works"))).id,
            quantity=Decimal("12"),
            sent_on=date(2026, 12, 9),
            good_quantity=Decimal("0"),
            rejected_quantity=Decimal("0"),
        )
    )
    await job("jali", "in_progress", "cutting", "20", date(2026, 12, 18), 1800)
    await job("lamp", "in_progress", "assembly", "15", date(2026, 12, 16), 960)
    tray = await job("tray", "in_progress", "coloring", "10", TODAY, 480)
    tray_stages = list(
        await session.scalars(select(ProductionJobStage).where(ProductionJobStage.job_id == tray.id))
    )
    booth = next(stage for stage in tray_stages if stage.operation_id == operations["coloring"].id)
    booth.problem_reason = "no material"
    booth.problem_note = "The matte black drum is down to 1.2 kg, short of this tray lot."
    booth.problem_opened_at = stamp(date(2026, 12, 11), 15)
    booth.worker_id = people["Imran Shaikh"].id
    booth.worker_name = "Imran Shaikh"
    session.add(booth)
    await job("diya", "pending", "cutting", "24", date(2026, 12, 20), 600)
    await job("bell", "awaiting_approval", "packaging", "30", date(2026, 12, 14), 2000)
    await job("loti", "completed", "packaging", "18", date(2026, 11, 27), 1600, started=date(2026, 11, 18))
    await job(
        "spoon",
        "cancelled",
        "shaping",
        "50",
        date(2026, 12, 6),
        400,
        reason="Haldi & Brass cut the spoon count after the sample.",
    )
    same_day = await job("spoon", "pending", "packaging", "8", TODAY, 180, started=TODAY)
    same_day.created_at = stamp(TODAY, 8)
    session.add(same_day)
    return {"overdue": overdue, "same_day": same_day}


async def add_purchases(session, suppliers, materials, goods, actor_id) -> None:
    incoming = PurchaseOrder(
        supplier_id=suppliers["ghatsheel"].id,
        notes="Brass sheet for the thali run",
        status="in_delivery",
        expected_vehicle_plate="MH12 KQ 4418",
        transport_mode="truck",
        driver_name="Ganesh Chavan",
        carrier_phone="9870104421",
        challan_number="GM-4418",
        created_by_user_id=actor_id,
        created_at=stamp(date(2026, 12, 11), 8),
    )
    failed = PurchaseOrder(
        supplier_id=suppliers["coral"].id,
        notes="Powder drum for the tray booth",
        status="in_delivery",
        expected_vehicle_plate="GJ05 HT 2291",
        arrived_vehicle_plate="GJ05 HT 1104",
        plate_mismatch_note="The drum arrived on a different tempo.",
        receipt_fail_reason="short count",
        receipt_fail_note="Booked 10 kg, the drum weighed 6.4 kg.",
        transport_mode="truck",
        driver_name="Salim Vohra",
        carrier_phone="9898012203",
        created_by_user_id=actor_id,
        created_at=stamp(date(2026, 12, 10), 15),
    )
    received = PurchaseOrder(
        supplier_id=suppliers["ghatsheel"].id,
        notes="CR sheet already on the rack",
        status="received",
        stock_received=True,
        expected_vehicle_plate="MH04 AB 9081",
        arrived_vehicle_plate="MH04 AB 9081",
        transport_mode="truck",
        driver_name="Suresh Bane",
        amount_paid=Decimal("18000"),
        created_by_user_id=actor_id,
        created_at=stamp(date(2026, 11, 20), 12),
    )
    cancelled = PurchaseOrder(
        supplier_id=suppliers["westcoast"].id,
        notes="Lacquer top-up",
        status="cancelled",
        status_before_cancel="in_delivery",
        cancel_reason="The tin was past the labelled date.",
        transport_mode="handcart",
        driver_name="Dilip Sawant",
        carrier_phone="9819762204",
        created_by_user_id=actor_id,
        created_at=stamp(date(2026, 12, 7), 13),
    )
    for order in (incoming, failed, received, cancelled):
        session.add(order)
    await session.flush()
    session.add(
        PurchaseOrderLine(
            purchase_order_id=incoming.id,
            raw_material_id=materials["brass"].id,
            quantity=Decimal("80"),
            unit_price=Decimal("610"),
            gst=True,
            gst_percent=18,
        )
    )
    session.add(
        PurchaseOrderLine(
            purchase_order_id=failed.id,
            raw_material_id=materials["powder"].id,
            quantity=Decimal("10"),
            unit_price=Decimal("420"),
            gst=True,
            gst_percent=18,
        )
    )
    session.add(
        PurchaseOrderLine(
            purchase_order_id=received.id,
            raw_material_id=materials["cr"].id,
            quantity=Decimal("200"),
            unit_price=Decimal("86"),
            gst=True,
            gst_percent=18,
        )
    )
    session.add(
        PurchaseOrderLine(
            purchase_order_id=cancelled.id,
            product_id=goods["bought"].id,
            quantity=Decimal("4"),
            unit_price=Decimal("240"),
            gst=False,
        )
    )
    session.add(
        PurchaseRequest(
            raw_material_id=materials["powder"].id,
            quantity=Decimal("10"),
            source="low_stock",
            status="open",
        )
    )
    session.add(
        PurchaseRequest(
            raw_material_id=materials["brass"].id,
            quantity=Decimal("80"),
            source="low_stock",
            status="open",
            purchase_order_id=incoming.id,
        )
    )


async def add_sales(session, goods, actor_id) -> None:
    haldi = Customer(
        name="Haldi & Brass",
        contact_person_name="Sonal Vartak",
        is_company=True,
        gst_number="27AABCH4412R1Z3",
        address="Laxmi Road, Pune",
        state="Maharashtra",
        phone_number="9822091184",
        email="sonal@haldi-brass.example",
    )
    lotus = Customer(
        name="Lotus Lane Stores",
        contact_person_name="Farhan Qureshi",
        is_company=True,
        gst_number="27AABCL9088T1Z1",
        address="Canada Corner, Nashik",
        state="Maharashtra",
        phone_number="9823017760",
        email="farhan@lotus-lane.example",
    )
    saurashtra = Customer(
        name="Saurashtra Temple Supply",
        contact_person_name="Bhavna Joshi",
        is_company=True,
        gst_number="24AABCS2201D1Z9",
        address="Kalavad Road, Rajkot",
        state="Gujarat",
        phone_number="9898210044",
        email="bhavna@saurashtra-temple.example",
    )
    stall = Customer(
        name="Neighbourhood Utensil Stall",
        contact_person_name="Gopal Shinde",
        is_company=False,
        address="Thursday market, Palghar",
        state="Maharashtra",
        phone_number="9765432108",
        email="gopal.shinde.stall@example",
    )
    for row in (haldi, lotus, saurashtra, stall):
        session.add(row)
    await session.flush()

    session.add(
        Sale(
            customer_id=stall.id,
            product_id=goods["spoon"].id,
            product_quantity=Decimal("12"),
            is_gst=False,
            bundles=2,
            progress=SalesProgress.ON_HOLD,
            note="Waiting until the stall confirms the Thursday count.",
        )
    )
    session.add(
        Sale(
            customer_id=lotus.id,
            product_id=goods["bell"].id,
            product_quantity=Decimal("20"),
            is_gst=True,
            bundles=4,
            progress=SalesProgress.DELIVERED,
            note="Left with the Nashik tempo on 2 December.",
        )
    )

    session.add(
        Sale(
            customer_id=haldi.id,
            product_id=goods["diya"].id,
            product_quantity=Decimal("8"),
            is_gst=True,
            bundles=2,
            progress=SalesProgress.IN_PROGRESS,
            note="Three-wick stands are still at the bench for the Pune sets.",
        )
    )
    session.add(
        Sale(
            customer_id=saurashtra.id,
            product_id=goods["loti"].id,
            product_quantity=Decimal("18"),
            is_gst=True,
            bundles=3,
            progress=SalesProgress.COMPLETED,
            note="Hammered lotis reached Rajkot and the bill is closed.",
        )
    )

    open_order = SalesOrder(
        customer_id=haldi.id,
        notes="Pune wedding sets, still on the floor",
        status="process",
        created_by_user_id=actor_id,
        delivery_charge=Decimal("450"),
        dispatch_by=stamp(date(2026, 12, 9), 16),
        turnaround_days=6,
        gst_billing=True,
        created_at=stamp(date(2026, 12, 3), 10),
    )
    rolling = SalesOrder(
        customer_id=lotus.id,
        notes="Bells and lamps on the Nashik road",
        status="in_delivery",
        created_by_user_id=actor_id,
        delivery_charge=Decimal("800"),
        dispatch_by=stamp(date(2026, 12, 11), 9),
        gst_billing=True,
        transport_mode="truck",
        driver_name="Yusuf Pathan",
        carrier_phone="9823019902",
        vehicle_plate="MH15 DE 6620",
        created_at=stamp(date(2026, 12, 10), 7),
    )
    done = SalesOrder(
        customer_id=saurashtra.id,
        notes="Rajkot temple lamps",
        status="delivered",
        created_by_user_id=actor_id,
        delivery_charge=Decimal("1200"),
        dispatch_by=stamp(date(2026, 11, 18), 8),
        gst_billing=True,
        transport_mode="truck",
        driver_name="Kishor Patel",
        vehicle_plate="GJ03 MN 1184",
        created_at=stamp(date(2026, 11, 12), 11),
    )
    cash = SalesOrder(
        customer_id=stall.id,
        notes="Thursday market spoons, no GST bill",
        status="delivered",
        created_by_user_id=actor_id,
        gst_billing=False,
        transport_mode="handcart",
        driver_name="Gopal Shinde",
        carrier_phone="9765432108",
        created_at=stamp(date(2026, 12, 4), 14),
    )
    dropped = SalesOrder(
        customer_id=haldi.id,
        notes="Spoon count withdrawn after the sample",
        status="cancelled",
        created_by_user_id=actor_id,
        gst_billing=True,
        created_at=stamp(date(2026, 12, 6), 12),
    )
    booked = SalesOrder(
        customer_id=lotus.id,
        notes="Window jali enquiry, not on the floor yet",
        status="initiated",
        created_by_user_id=actor_id,
        gst_billing=True,
        turnaround_days=12,
        created_at=stamp(date(2026, 12, 11), 17),
    )
    for order in (open_order, rolling, done, cash, dropped, booked):
        session.add(order)
    await session.flush()
    session.add(SalesOrderLine(sales_order_id=open_order.id, product_id=goods["thali"].id, quantity=Decimal("24"), unit_price=Decimal("890"), gst=True))
    session.add(SalesOrderLine(sales_order_id=rolling.id, product_id=goods["bell"].id, quantity=Decimal("20"), unit_price=Decimal("180"), gst=True))
    session.add(SalesOrderLine(sales_order_id=done.id, product_id=goods["lamp"].id, quantity=Decimal("30"), unit_price=Decimal("340"), gst=True))
    session.add(SalesOrderLine(sales_order_id=cash.id, product_id=goods["spoon"].id, quantity=Decimal("40"), unit_price=Decimal("95"), gst=False))
    session.add(SalesOrderLine(sales_order_id=dropped.id, product_id=goods["spoon"].id, quantity=Decimal("50"), unit_price=Decimal("95"), gst=True))
    session.add(SalesOrderLine(sales_order_id=booked.id, product_id=goods["jali"].id, quantity=Decimal("6"), unit_price=Decimal("1450"), gst=True))
    await session.flush()

    await add_invoice(
        session,
        open_order,
        haldi,
        goods["thali"],
        "Kaveri/26/014",
        "unpaid",
        Decimal("21360"),
        Decimal("1281.60"),
        Decimal("1281.60"),
        Decimal("0"),
        Decimal("450"),
        Decimal("24373.20"),
        Decimal("0"),
        True,
        12,
        "24",
    )
    partial = await add_invoice(
        session,
        done,
        saurashtra,
        goods["lamp"],
        "Kaveri/26/009",
        "partial",
        Decimal("10200"),
        Decimal("0"),
        Decimal("0"),
        Decimal("1224"),
        Decimal("1200"),
        Decimal("12624"),
        Decimal("5000"),
        False,
        12,
        "30",
    )
    paid = await add_invoice(
        session,
        cash,
        stall,
        goods["spoon"],
        "Kaveri/26/011",
        "paid",
        Decimal("3800"),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
        Decimal("3800"),
        Decimal("3800"),
        True,
        0,
        "40",
    )
    session.add(
        Payment(
            invoice_id=paid.id,
            amount=Decimal("3800"),
            method="cash",
            note="Counted at the Thursday stall",
            recorded_by_user_id=actor_id,
        )
    )
    session.add(
        Payment(
            invoice_id=partial.id,
            amount=Decimal("5000"),
            method="bank",
            note="Part payment from Rajkot before the balance",
            recorded_by_user_id=actor_id,
        )
    )


async def add_invoice(
    session, order, customer, good, number, status, taxable, cgst, sgst, igst, delivery, total, paid, same_state, rate, quantity
) -> Invoice:
    row = Invoice(
        sales_order_id=order.id,
        customer_id=customer.id,
        number=number,
        status=status,
        same_state=same_state,
        taxable_amount=taxable,
        cgst_amount=cgst,
        sgst_amount=sgst,
        igst_amount=igst,
        delivery_charge=delivery,
        total_amount=total,
        amount_paid=paid,
    )
    session.add(row)
    await session.flush()
    session.add(
        InvoiceLine(
            invoice_id=row.id,
            product_id=good.id,
            description=good.product_name,
            hsn_code=good.hsn_code,
            quantity=Decimal(quantity),
            unit_price=good.sale_price_without_gst,
            gst_rate=Decimal(rate),
            taxable_amount=taxable,
            cgst_amount=cgst,
            sgst_amount=sgst,
            igst_amount=igst,
        )
    )
    return row


async def add_notices(session, user_ids, jobs) -> None:
    notes = [
        (
            "Brass sheet is under the line",
            "Brass sheet 22 gauge is at 18 kg. The reorder line is 40 kg.",
            "low_stock",
            "/materials",
        ),
        (
            "Matte black powder is almost out",
            "1.2 kg is left in the booth. The tray job still needs a full drum.",
            "low_stock",
            "/materials",
        ),
        (
            "Deadline passed · Kansa thali 12 inch",
            "The thali lot is still in polishing after 8 December. Buffing lathe 2 is down.",
            "job_deadline",
            "/production",
        ),
        (
            "Spoon lot cancelled",
            "Haldi & Brass cut the spoon count after the sample. The shaping stage was not started.",
            "job_cancelled",
            "/production",
        ),
        (
            "Ghatsheel truck is on the road",
            "MH12 KQ 4418, driver Ganesh Chavan, challan GM-4418. 80 kg of brass sheet.",
            "purchase_incoming",
            "/purchases",
        ),
        (
            "Coral drum failed the count",
            "Booked 10 kg of matte black powder. The drum weighed 6.4 kg and the plate did not match.",
            "purchases",
            "/purchases",
        ),
        (
            "Pune sets are late to leave",
            "Haldi & Brass was due out on 9 December. The thalis are still in polishing.",
            "dispatches",
            "/sales",
        ),
        (
            "Nashik bells have left",
            "MH15 DE 6620, driver Yusuf Pathan. Twenty temple bells for Lotus Lane Stores.",
            "sales_dispatched",
            "/sales",
        ),
        (
            "Pack the Rajkot lamps",
            "Saurashtra Temple Supply is already marked delivered. Invoice Kaveri/26/009 is only partly paid.",
            "packaging",
            "/sales",
        ),
        (
            "Thali lot is waiting for approval",
            "The small temple bells are packed and waiting for a sign-off.",
            "job_approval",
            "/production",
        ),
        (
            "Update the spoon lot today",
            "A same-day spoon lot is still untouched on the packaging bench.",
            "job_same_day",
            f"/production?job={jobs['same_day'].id}",
        ),
        (
            "Polishing moved the thali lot",
            "Savita Ghorpade has the thalis. Buffing lathe 2 stopped before the lot was finished.",
            "job_stage",
            "/production",
        ),
        (
            "Hammered lotis are finished",
            "Eighteen hammered lotis left packaging on 28 November.",
            "job_completed",
            "/production",
        ),
        (
            "Temple bells need a sign-off",
            "Thirty small temple bells are packed and waiting.",
            "job_approvals",
            "/production",
        ),
        (
            "CR sheet is on the rack",
            "Ghatsheel delivered 200 kg of CR sheet 0.8 mm. Suresh Bane, plate MH04 AB 9081.",
            "purchase_received",
            "/purchases",
        ),
        (
            "Rajkot lamps were delivered",
            "Thirty brass oil lamps reached Saurashtra Temple Supply.",
            "sold_goods",
            "/sales",
        ),
        (
            "Rajkot sent part of the lamp bill",
            "Rs 5,000 reached the bank against Kaveri/26/009. The balance is still open.",
            "payments",
            "/accountant/payments",
        ),
        (
            "Ask Ghatsheel for more brass sheet",
            "The reorder for 80 kg of brass sheet 22 gauge is still open.",
            "stock_request",
            "/purchases",
        ),
        (
            "Leela Pawar was off on 7 December",
            "Shaping ran without Leela that day. The thali scrap that week is still hers.",
            "attendance",
            "/departments",
        ),
        (
            "Shaping scrap is over the line",
            "Leela Pawar's thali shaping is over the 5% scrap line for this month.",
            "floor",
            "/production",
        ),
    ]
    for title, body, kind, link in notes:
        for user_id in user_ids:
            session.add(Notification(user_id=user_id, title=title, body=body, kind=kind, link=link))


def main() -> None:
    asyncio.run(_main())


async def _main() -> None:
    from app.db.model_registry import import_models

    import_models()
    pg = PostgresSession()
    try:
        async with pg._sessionmaker() as session:
            await load(session)
    finally:
        await pg._engine.dispose()


if __name__ == "__main__":
    main()
