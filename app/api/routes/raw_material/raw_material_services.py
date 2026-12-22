from decimal import Decimal
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import func, select

from app.api.routes.inventory.inventory_services import InventoryService, qty
from app.api.routes.item_record.item_record_schemas import ItemRecordRead
from app.api.routes.item_record.item_record_services import material_record
from app.api.routes.product.product_model import MeasurementUnit
from app.api.routes.raw_material.raw_material_model import RawMaterial, RawMaterialCategory
from app.api.routes.raw_material.raw_material_schemas import (
    RawMaterialCategoryCreate,
    RawMaterialCategoryRead,
    RawMaterialCategoryUpdate,
    RawMaterialCreate,
    ReplaceRequest,
    RawMaterialOption,
    RawMaterialRead,
    RawMaterialUpdate,
    MaterialLedgerEntry,
    MaterialLedgerItem,
    MaterialLedgerLocation,
    MaterialLedgerRead,
)
from app.api.routes.supplier.supplier_model import RawMaterialSupplier, Supplier
from app.api.schemas.pagination import PaginatedResponse, PaginationParams
from app.db.repository import (
    apply_changes,
    commit_or_conflict,
    create_model,
    delete_model,
    get_or_404,
    list_models,
    to_page,
    update_model,
)

_KINDS = {"sheet", "polish", "color", "other"}
_GROUPS = {"core", "other"}
_ITEM_CLASSES = {"RAW_MATERIAL", "PART", "SCRAP", "OTHER"}
_SCRAP_SOURCES = {"RAW_MATERIAL", "OPERATIONAL"}
_TAX_MODES = {"GST_ONLY", "BOTH"}
_SHEET_FAMILIES = {"pharma", "pl"}
_OTHER_FAMILIES = {"circle", "bought parts"}
_FAMILIES = _SHEET_FAMILIES | _OTHER_FAMILIES


class RawMaterialService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_categories(
        self, pagination: PaginationParams
    ) -> PaginatedResponse[RawMaterialCategoryRead]:
        rows, total = await list_models(self.session, RawMaterialCategory, pagination)
        return to_page(
            [RawMaterialCategoryRead.model_validate(row) for row in rows], total, pagination
        )

    async def create_category(self, data: RawMaterialCategoryCreate) -> RawMaterialCategoryRead:
        if data.parent_id is not None:
            await get_or_404(self.session, RawMaterialCategory, data.parent_id)
        row = await create_model(self.session, RawMaterialCategory, data)
        return RawMaterialCategoryRead.model_validate(row)

    async def update_category(
        self, category_id: UUID, data: RawMaterialCategoryUpdate
    ) -> RawMaterialCategoryRead:
        if data.parent_id is not None:
            await self._assert_parent(category_id, data.parent_id)
        row = await update_model(self.session, RawMaterialCategory, category_id, data)
        return RawMaterialCategoryRead.model_validate(row)

    async def delete_category(self, category_id: UUID) -> None:
        await get_or_404(self.session, RawMaterialCategory, category_id)
        used = int(
            await self.session.scalar(
                select(func.count()).select_from(RawMaterial).where(RawMaterial.category_id == category_id)
            )
            or 0
        )
        if used:
            raise HTTPException(
                status_code=409,
                detail=f"{used} materials use this category. Move them to another category before removing it.",
            )
        children = int(
            await self.session.scalar(
                select(func.count())
                .select_from(RawMaterialCategory)
                .where(RawMaterialCategory.parent_id == category_id)
            )
            or 0
        )
        if children:
            raise HTTPException(status_code=409, detail="Move the subcategories before removing this category.")
        await delete_model(self.session, RawMaterialCategory, category_id)

    async def replace_category(self, category_id: UUID, data: ReplaceRequest) -> RawMaterialCategoryRead:
        await get_or_404(self.session, RawMaterialCategory, category_id)
        if data.replacement_id is not None:
            if data.replacement_id == category_id:
                raise HTTPException(status_code=400, detail="Pick a different category")
            replacement = await get_or_404(self.session, RawMaterialCategory, data.replacement_id)
        else:
            replacement = RawMaterialCategory(
                name=data.temporary_name.strip(),
                expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            )
            self.session.add(replacement)
            await self.session.flush()
        await self.session.execute(
            update(RawMaterial).where(RawMaterial.category_id == category_id).values(category_id=replacement.id)
        )
        await self.session.delete(await get_or_404(self.session, RawMaterialCategory, category_id))
        await commit_or_conflict(self.session)
        await self.session.refresh(replacement)
        return RawMaterialCategoryRead.model_validate(replacement)

    async def list_materials(
        self,
        pagination: PaginationParams,
        *,
        query: str | None,
        show_prices: bool,
        brief: bool = False,
        remnants: bool = False,
        item_class: str | None = None,
    ) -> PaginatedResponse[RawMaterialRead]:
        statement = select(RawMaterial)
        count = select(func.count()).select_from(RawMaterial)
        if item_class:
            chosen = "SCRAP" if item_class == "OTHER" else item_class
            self._item_class(chosen)
            statement = statement.where(RawMaterial.item_class == chosen)
            count = count.where(RawMaterial.item_class == chosen)
        if remnants:
            statement = statement.where(RawMaterial.is_remnant.is_(True))
            count = count.where(RawMaterial.is_remnant.is_(True))
        if query:
            like = f"%{query.strip()}%"
            statement = statement.where(RawMaterial.name.ilike(like))
            count = count.where(RawMaterial.name.ilike(like))
        total = int(await self.session.scalar(count) or 0)
        rows = list(
            await self.session.scalars(
                statement.order_by(RawMaterial.name).offset(pagination.offset).limit(pagination.page_size)
            )
        )
        if brief:
            return to_page([self._priced(RawMaterialRead.model_validate(row), show_prices) for row in rows], total, pagination)
        held = await InventoryService(self.session).held_map(raw_material_ids=[row.id for row in rows])
        return to_page(
            [self._present_held(row, held.get(row.id, Decimal("0")), show_prices) for row in rows],
            total,
            pagination,
        )

    async def options(self, query: str | None) -> list[RawMaterialOption]:
        statement = select(RawMaterial).order_by(RawMaterial.name).limit(30)
        if query:
            statement = statement.where(RawMaterial.name.ilike(f"%{query.strip()}%"))
        rows = await self.session.scalars(statement)
        return [RawMaterialOption.model_validate(row) for row in rows]

    async def get_material(self, material_id: UUID, *, show_prices: bool) -> RawMaterialRead:
        return await self._present(await get_or_404(self.session, RawMaterial, material_id), show_prices)

    async def material_metrics(self, material_id: UUID, *, show_prices: bool) -> ItemRecordRead:
        return await material_record(self.session, material_id, show_prices=show_prices)

    async def material_ledger(
        self,
        material_id: UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> MaterialLedgerRead:
        row = await get_or_404(self.session, RawMaterial, material_id)
        snapshot = await InventoryService(self.session).material_snapshot(row)
        unit = await self.session.get(MeasurementUnit, row.measurement_unit_id)
        category = await self.session.get(RawMaterialCategory, row.category_id) if row.category_id else None
        locations = [
            MaterialLedgerLocation(location_name="Plant", quantity=qty(snapshot["on_hand"])),
        ]
        hold_rows = (
            await self.session.execute(
                text(
                    """
                    SELECT coalesce(o.name, 'Unassigned') AS location_name,
                           coalesce(sum(r.quantity), 0) AS quantity
                    FROM stock_reservations r
                    LEFT JOIN production_job_inputs i
                      ON r.source_type = 'production_job_input' AND i.id = r.source_id
                    LEFT JOIN production_jobs j ON j.id = i.job_id
                    LEFT JOIN operations o ON o.id = j.current_operation_id
                    WHERE r.status = 'held' AND r.raw_material_id = :item_id
                    GROUP BY coalesce(o.name, 'Unassigned')
                    ORDER BY 1
                    """
                ),
                {"item_id": material_id},
            )
        ).mappings().all()
        for hold in hold_rows:
            locations.append(
                MaterialLedgerLocation(location_name=hold["location_name"], quantity=qty(hold["quantity"]))
            )
        total_entries = int(
            await self.session.scalar(
                text("SELECT count(*) FROM inventory_movements WHERE raw_material_id = :item_id"),
                {"item_id": material_id},
            )
            or 0
        )
        move_rows = (
            await self.session.execute(
                text(
                    """
                    SELECT created_at, quantity, reason, source_type, source_id, note
                    FROM inventory_movements
                    WHERE raw_material_id = :item_id
                    ORDER BY created_at DESC, id DESC
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {"item_id": material_id, "limit": limit, "offset": offset},
            )
        ).mappings().all()
        entries = [_ledger_entry(move) for move in move_rows]
        return MaterialLedgerRead(
            item=MaterialLedgerItem(
                id=row.id,
                name=row.name,
                item_class=row.item_class,
                category=category.name if category else "—",
                unit=unit.name if unit else "—",
            ),
            total_stock=qty(snapshot["on_hand"]),
            stock_by_location=locations,
            entries=entries,
            total_entries=total_entries,
        )

    async def create_bought_part(self, name: str, *, show_prices: bool) -> RawMaterialRead:
        category = await self._named_category("Bought parts")
        unit = await self._piece_unit()
        return await self.create_material(
            RawMaterialCreate(
                name=name.strip(),
                quantity=Decimal("0"),
                measurement_unit_id=unit.id,
                category_id=category.id,
                kind="other",
                stock_group="other",
                item_class="PART",
            ),
            show_prices=show_prices,
        )

    async def create_material(self, data: RawMaterialCreate, *, show_prices: bool) -> RawMaterialRead:
        self._group(data.stock_group)
        item_class = "SCRAP" if data.item_class == "OTHER" else data.item_class
        category_id = data.category_id
        if item_class == "PART" and category_id is None:
            category_id = (await self._named_category("Bought parts")).id
        if item_class == "RAW_MATERIAL" and category_id is None:
            raise HTTPException(status_code=400, detail="Choose a category")
        family = await self._family(category_id) if category_id else ""
        if data.supplier_id is not None:
            await self._assert_material_supplier(data.supplier_id)
        payload = data.model_dump()
        payload["category_id"] = category_id
        payload["item_class"] = self._resolved_class(item_class, family)
        self._scrap_fields(payload)
        row = RawMaterial.model_validate(payload)
        row.kind = _kind_for(family, data.kind) if family else (data.kind if data.kind in _KINDS else "other")
        row.thickness = _blank(row.thickness)
        row.grade = _blank(row.grade)
        row.size = _blank(row.size)
        if family == "bought parts" and row.item_class != "PART":
            row.thickness = None
            row.grade = None
            row.size = None
        row.is_remnant = False
        if row.item_class != "SCRAP":
            row.parent_raw_material_id = None
            row.scrap_source = None
        self.session.add(row)
        await self.session.flush()
        if data.supplier_id is not None:
            await self._ensure_link(row.id, data.supplier_id)
        await commit_or_conflict(self.session)
        await self.session.refresh(row)
        return await self._present(row, show_prices)

    async def update_material(
        self, material_id: UUID, data: RawMaterialUpdate, *, show_prices: bool
    ) -> RawMaterialRead:
        row = await get_or_404(self.session, RawMaterial, material_id)
        if data.stock_group is not None:
            self._group(data.stock_group)
        if data.item_class is not None:
            self._item_class(data.item_class)
        changes = data.model_dump(exclude_unset=True)
        category_id = changes.get("category_id", row.category_id)
        if category_id is not None:
            family = await self._family(category_id)
            requested = changes.get("kind", row.kind)
            changes["kind"] = _kind_for(family, requested)
            if family == "bought parts" and (changes.get("item_class") or row.item_class) != "PART":
                changes["thickness"] = None
                changes["grade"] = None
                changes["size"] = None
        previous_supplier = row.supplier_id
        kept_quantity = row.quantity
        if "quantity" in changes:
            from app.api.routes.inventory.inventory_services import qty

            incoming = qty(changes["quantity"])
            if incoming != qty(row.quantity):
                raise HTTPException(
                    status_code=400,
                    detail="Change on-hand quantity with a counted adjustment",
                )
        apply_changes(row, data)
        if "kind" in changes:
            row.kind = changes["kind"]
        if changes.get("thickness") is None and "thickness" in changes:
            row.thickness = None
        if changes.get("grade") is None and "grade" in changes:
            row.grade = None
        if changes.get("size") is None and "size" in changes:
            row.size = None
        row.quantity = kept_quantity
        if "thickness" in changes:
            row.thickness = _blank(row.thickness)
        if "grade" in changes:
            row.grade = _blank(row.grade)
        if "size" in changes:
            row.size = _blank(row.size)
        if "supplier_id" in changes:
            await self._sync_supplier_link(row.id, previous_supplier, row.supplier_id)
        self.session.add(row)
        await commit_or_conflict(self.session)
        await self.session.refresh(row)
        return await self._present(row, show_prices)

    async def delete_material(self, material_id: UUID) -> None:
        await delete_model(self.session, RawMaterial, material_id)

    async def _present(self, row: RawMaterial, show_prices: bool) -> RawMaterialRead:
        snapshot = await InventoryService(self.session).material_snapshot(row)
        return self._present_held(row, snapshot["held"], show_prices)

    def _present_held(self, row: RawMaterial, held: Decimal, show_prices: bool) -> RawMaterialRead:
        from app.api.routes.inventory.inventory_services import _status, qty

        snapshot = _status(qty(row.quantity), held, qty(row.alert_quantity), False)
        data = RawMaterialRead.model_validate(row).model_copy(
            update={
                "on_hand": snapshot["on_hand"],
                "held": snapshot["held"],
                "available": snapshot["available"],
                "stock_status": snapshot["status"],
            }
        )
        return self._priced(data, show_prices)

    @staticmethod
    def _priced(data: RawMaterialRead, show_prices: bool) -> RawMaterialRead:
        if not show_prices:
            data.price = None
            data.purchase_price = None
        return data

    async def _assert_material_supplier(self, supplier_id: UUID) -> Supplier:
        supplier = await get_or_404(self.session, Supplier, supplier_id)
        if supplier.supply_kind == "products":
            raise HTTPException(status_code=400, detail="This supplier only supplies products")
        return supplier

    async def _ensure_link(self, material_id: UUID, supplier_id: UUID) -> None:
        existing = await self.session.scalar(
            select(RawMaterialSupplier).where(
                RawMaterialSupplier.raw_material_id == material_id,
                RawMaterialSupplier.supplier_id == supplier_id,
            )
        )
        if existing is None:
            self.session.add(
                RawMaterialSupplier(raw_material_id=material_id, supplier_id=supplier_id)
            )

    async def _sync_supplier_link(
        self, material_id: UUID, previous: UUID | None, current: UUID | None
    ) -> None:
        if current is not None:
            await self._assert_material_supplier(current)
        if previous and previous != current:
            link = await self.session.scalar(
                select(RawMaterialSupplier).where(
                    RawMaterialSupplier.raw_material_id == material_id,
                    RawMaterialSupplier.supplier_id == previous,
                )
            )
            if link is not None:
                await self.session.delete(link)
                await self.session.flush()
        if current is not None:
            await self._ensure_link(material_id, current)

    async def _family(self, category_id: UUID) -> str:
        seen: set[UUID] = set()
        current: UUID | None = category_id
        names: list[str] = []
        while current is not None and current not in seen:
            seen.add(current)
            row = await get_or_404(self.session, RawMaterialCategory, current)
            names.append(row.name.strip().lower())
            current = row.parent_id
        for name in reversed(names):
            if name in _FAMILIES:
                return name
        return names[-1] if names else ""

    async def _assert_parent(self, category_id: UUID, parent_id: UUID) -> None:
        if parent_id == category_id:
            raise HTTPException(status_code=400, detail="A category cannot sit under itself")
        seen: set[UUID] = set()
        current: UUID | None = parent_id
        while current is not None and current not in seen:
            if current == category_id:
                raise HTTPException(status_code=400, detail="That parent is already under this category")
            seen.add(current)
            row = await get_or_404(self.session, RawMaterialCategory, current)
            current = row.parent_id

    async def _named_category(self, name: str) -> RawMaterialCategory:
        found = await self.session.scalar(
            select(RawMaterialCategory).where(func.lower(RawMaterialCategory.name) == name.lower())
        )
        if found is not None:
            return found
        return await create_model(
            self.session,
            RawMaterialCategory,
            RawMaterialCategoryCreate(name=name),
        )

    async def _piece_unit(self) -> MeasurementUnit:
        found = await self.session.scalar(
            select(MeasurementUnit).where(func.lower(MeasurementUnit.name) == "piece")
        )
        if found is not None:
            return found
        row = MeasurementUnit(name="Piece", abbreviation="pc")
        self.session.add(row)
        await self.session.flush()
        return row

    @staticmethod
    def _group(value: str) -> None:
        if value not in _GROUPS:
            raise HTTPException(status_code=400, detail="Stock group must be core or other")

    @staticmethod
    def _item_class(value: str) -> None:
        if value not in _ITEM_CLASSES:
            raise HTTPException(status_code=400, detail="item_class must be RAW_MATERIAL, PART, or SCRAP")

    def _resolved_class(self, value: str | None, family: str) -> str:
        chosen = value or ("PART" if family == "bought parts" else "RAW_MATERIAL")
        if chosen == "OTHER":
            chosen = "SCRAP"
        self._item_class(chosen)
        return chosen

    @staticmethod
    def _scrap_fields(payload: dict) -> None:
        item_class = payload.get("item_class")
        source = payload.get("scrap_source")
        mode = payload.get("tax_handling_mode")
        if item_class != "SCRAP":
            payload["scrap_source"] = None
            if mode and mode not in _TAX_MODES:
                raise HTTPException(status_code=400, detail="tax_handling_mode must be GST_ONLY or BOTH")
            return
        if source not in _SCRAP_SOURCES:
            raise HTTPException(status_code=400, detail="scrap_source must be RAW_MATERIAL or OPERATIONAL")
        if not mode:
            mode = "GST_ONLY" if source == "RAW_MATERIAL" else "BOTH"
        if mode not in _TAX_MODES:
            raise HTTPException(status_code=400, detail="tax_handling_mode must be GST_ONLY or BOTH")
        payload["tax_handling_mode"] = mode


def _kind_for(family: str, requested: str) -> str:
    if family in _SHEET_FAMILIES:
        return "sheet"
    if family in _OTHER_FAMILIES:
        return "other"
    if requested in {"polish", "color"}:
        return "other"
    if requested not in _KINDS:
        raise HTTPException(status_code=400, detail="Kind must be sheet, polish, color, or other")
    return requested


def _blank(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _ledger_entry(row: dict) -> MaterialLedgerEntry:
    amount = qty(row["quantity"])
    source_type = _entry_label(row["reason"], row["source_type"])
    reference_id = row["source_id"]
    return MaterialLedgerEntry(
        date=row["created_at"],
        source_type=source_type,
        reference_no=str(reference_id) if reference_id else (row["reason"] or "—"),
        reference_id=reference_id,
        location_name="Plant",
        qty_in=amount if amount > 0 else Decimal("0"),
        qty_out=-amount if amount < 0 else Decimal("0"),
        notes=row["note"],
    )


def _entry_label(reason: str | None, source_type: str | None) -> str:
    reason = reason or ""
    source_type = source_type or ""
    if reason == "purchase_receive" or source_type == "purchase_order":
        return "Purchase"
    if reason in {"adjustment", "sample_in", "sample_out"} or source_type == "adjustment":
        return "Adjustment"
    if source_type in {"sales_order", "sale"} or reason in {"sale", "dispatch"}:
        return "Dispatch"
    if source_type in {"production_job", "production_job_input", "floor"} or reason in {
        "consume",
        "sheet_use",
        "produce",
    }:
        return "Production"
    return reason or source_type or "Movement"

