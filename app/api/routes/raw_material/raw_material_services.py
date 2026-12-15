from decimal import Decimal
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import func, select

from app.api.routes.inventory.inventory_services import InventoryService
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
    ) -> PaginatedResponse[RawMaterialRead]:
        statement = select(RawMaterial)
        count = select(func.count()).select_from(RawMaterial)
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
            ),
            show_prices=show_prices,
        )

    async def create_material(self, data: RawMaterialCreate, *, show_prices: bool) -> RawMaterialRead:
        self._group(data.stock_group)
        family = await self._family(data.category_id)
        if data.supplier_id is not None:
            await self._assert_material_supplier(data.supplier_id)
        row = RawMaterial.model_validate(data.model_dump())
        row.kind = _kind_for(family, data.kind)
        row.thickness = _blank(row.thickness)
        row.grade = _blank(row.grade)
        row.size = _blank(row.size)
        if family == "bought parts":
            row.thickness = None
            row.grade = None
            row.size = None
        row.is_remnant = False
        row.parent_raw_material_id = None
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
        changes = data.model_dump(exclude_unset=True)
        category_id = changes.get("category_id", row.category_id)
        if category_id is not None:
            family = await self._family(category_id)
            requested = changes.get("kind", row.kind)
            changes["kind"] = _kind_for(family, requested)
            if family == "bought parts":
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

