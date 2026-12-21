from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.db_dependency import PGSessionDep
from app.api.dependencies import (
    CurrentUserDep,
    RawMaterialServiceDep,
    assert_any_tab_view,
    assert_tab_permission,
)
from app.api.routes.item_record.item_record_schemas import ItemRecordRead
from app.api.routes.raw_material.raw_material_schemas import (
    BoughtPartCreate,
    MaterialLedgerRead,
    RawMaterialCategoryCreate,
    RawMaterialCategoryRead,
    RawMaterialCategoryUpdate,
    RawMaterialCreate,
    ReplaceRequest,
    RawMaterialOption,
    RawMaterialRead,
    RawMaterialUpdate,
)
from app.api.schemas.pagination import PaginatedResponse, PaginationDep
from app.api.security.permissions import can_see_prices

router = APIRouter(prefix="/raw-materials", tags=["raw materials"])

_MATERIAL_LOOKUPS = ("materials", "purchases", "production", "sales", "products")


@router.get("/categories", response_model=PaginatedResponse[RawMaterialCategoryRead])
async def list_categories(
    service: RawMaterialServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PaginatedResponse[RawMaterialCategoryRead]:
    await assert_any_tab_view(session, user, _MATERIAL_LOOKUPS)
    return await service.list_categories(pagination)


@router.post(
    "/categories",
    response_model=RawMaterialCategoryRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_category(
    data: RawMaterialCategoryCreate,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> RawMaterialCategoryRead:
    await assert_tab_permission(session, user, "materials", "edit")
    return await service.create_category(data)


@router.patch("/categories/{category_id}", response_model=RawMaterialCategoryRead)
async def update_category(
    category_id: UUID,
    data: RawMaterialCategoryUpdate,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> RawMaterialCategoryRead:
    await assert_tab_permission(session, user, "materials", "edit")
    return await service.update_category(category_id, data)


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category(
    category_id: UUID,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> None:
    await assert_tab_permission(session, user, "materials", "edit")
    await service.delete_category(category_id)


@router.post("/categories/{category_id}/replace", response_model=RawMaterialCategoryRead)
async def replace_category(
    category_id: UUID,
    data: ReplaceRequest,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> RawMaterialCategoryRead:
    await assert_tab_permission(session, user, "materials", "edit")
    return await service.replace_category(category_id, data)


@router.get("/options", response_model=list[RawMaterialOption])
async def material_options(
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    q: str | None = None,
) -> list[RawMaterialOption]:
    await assert_any_tab_view(session, user, _MATERIAL_LOOKUPS)
    return await service.options(q)


@router.get("/", response_model=PaginatedResponse[RawMaterialRead], response_model_exclude_none=True)
async def list_materials(
    service: RawMaterialServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    q: str | None = None,
    brief: bool = False,
    remnants: bool = False,
    item_class: str | None = Query(default=None),
) -> PaginatedResponse[RawMaterialRead]:
    role_name = await assert_any_tab_view(session, user, _MATERIAL_LOOKUPS)
    return await service.list_materials(
        pagination,
        query=q,
        show_prices=can_see_prices(role_name),
        brief=brief,
        remnants=remnants,
        item_class=item_class,
    )


@router.post("/", response_model=RawMaterialRead, status_code=status.HTTP_201_CREATED, response_model_exclude_none=True)
async def create_material(
    data: RawMaterialCreate,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> RawMaterialRead:
    role_name = await assert_tab_permission(session, user, "materials", "edit")
    return await service.create_material(data, show_prices=can_see_prices(role_name))


@router.post(
    "/bought-parts",
    response_model=RawMaterialRead,
    status_code=status.HTTP_201_CREATED,
    response_model_exclude_none=True,
)
async def create_bought_part(
    data: BoughtPartCreate,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> RawMaterialRead:
    role_name = await assert_tab_permission(session, user, "materials", "edit")
    return await service.create_bought_part(data.name, show_prices=can_see_prices(role_name))


@router.get("/{material_id}/metrics", response_model=ItemRecordRead)
async def material_metrics(
    material_id: UUID,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ItemRecordRead:
    role_name = await assert_tab_permission(session, user, "materials", "view")
    return await service.material_metrics(material_id, show_prices=can_see_prices(role_name))


@router.get("/{material_id}/ledger", response_model=MaterialLedgerRead)
async def material_ledger(
    material_id: UUID,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    plant_id: UUID | None = Query(default=None),
) -> MaterialLedgerRead:
    await assert_tab_permission(session, user, "materials", "view")
    _ = plant_id
    return await service.material_ledger(material_id, limit=limit, offset=offset)


@router.get("/{material_id}", response_model=RawMaterialRead, response_model_exclude_none=True)
async def get_material(
    material_id: UUID,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> RawMaterialRead:
    role_name = await assert_tab_permission(session, user, "materials", "view")
    return await service.get_material(material_id, show_prices=can_see_prices(role_name))


@router.patch("/{material_id}", response_model=RawMaterialRead, response_model_exclude_none=True)
async def update_material(
    material_id: UUID,
    data: RawMaterialUpdate,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> RawMaterialRead:
    role_name = await assert_tab_permission(session, user, "materials", "edit")
    return await service.update_material(material_id, data, show_prices=can_see_prices(role_name))


@router.delete("/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_material(
    material_id: UUID,
    service: RawMaterialServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> None:
    await assert_tab_permission(session, user, "materials", "edit")
    await service.delete_material(material_id)
