from fastapi import APIRouter, status

from app.api.db_dependency import PGSessionDep
from app.api.dependencies import CurrentUserDep, InventoryServiceDep, assert_tab_permission
from app.api.routes.inventory.inventory_schemas import AdjustmentCreate, StockRequestCreate

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.post("/adjustments", status_code=status.HTTP_204_NO_CONTENT)
async def adjust_stock(
    data: AdjustmentCreate,
    service: InventoryServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> None:
    tab = "products" if data.product_id else "materials"
    await assert_tab_permission(session, user, tab, "edit")
    await service.adjust(
        actor=user,
        quantity_delta=data.quantity_delta,
        reason=data.reason,
        product_id=data.product_id,
        raw_material_id=data.raw_material_id,
    )


@router.post("/requests", status_code=status.HTTP_201_CREATED)
async def request_stock(
    data: StockRequestCreate,
    service: InventoryServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> dict:
    tab = "products" if data.product_id else "materials"
    await assert_tab_permission(session, user, tab, "view")
    row = await service.request_stock(
        actor=user,
        quantity=data.quantity,
        note=data.note,
        product_id=data.product_id,
        raw_material_id=data.raw_material_id,
    )
    return {"id": row.id, "status": row.status}
