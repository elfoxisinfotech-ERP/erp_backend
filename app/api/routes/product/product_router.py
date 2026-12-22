from datetime import date
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.dependencies import (
    CurrentUserDep,
    ProductServiceDep,
    PGSessionDep,
    assert_any_tab_view,
    assert_tab_permission,
)
from app.api.routes.item_record.item_record_schemas import ItemRecordRead
from app.api.routes.product.product_schemas import (
    ComponentRead,
    ComponentWrite,
    MeasurementUnitCreate,
    MeasurementUnitRead,
    MeasurementUnitUpdate,
    ProductActivityRead,
    ProductCategoryCreate,
    ProductCategoryRead,
    ProductCategoryUpdate,
    ProductCreate,
    ProductOption,
    ProductRead,
    ProductUpdate,
    ReplaceRequest,
    RouteStepRead,
    RouteWrite,
)
from app.api.routes.user.user_model import Role
from app.api.schemas.pagination import PaginatedResponse, PaginationDep
from app.api.security.permissions import (
    EDIT_INVENTORY,
    VIEW_INVENTORY,
    can_see_prices,
    forbid,
    role_has,
)

router = APIRouter(tags=["products"])


async def _role_name(session: PGSessionDep, user: CurrentUserDep) -> str:
    role = await session.get(Role, user.role_id)
    return role.role_name if role else ""


async def _viewer(session: PGSessionDep, user: CurrentUserDep) -> str:
    return await assert_any_tab_view(session, user, ("products", "production", "sales", "purchases"))


async def _editor(session: PGSessionDep, user: CurrentUserDep) -> str:
    return await assert_tab_permission(session, user, "products", "edit")


async def _editor_or_materials(session: PGSessionDep, user: CurrentUserDep) -> None:
    from app.api.security.permissions import effective_tab_permissions, tab_allows

    name = await _role_name(session, user)
    permissions = effective_tab_permissions(user.tab_permissions, name)
    if tab_allows(permissions, "products", "edit") or tab_allows(permissions, "materials", "edit"):
        return
    forbid()


@router.get("/measurement-units", response_model=PaginatedResponse[MeasurementUnitRead])
async def list_units(
    service: ProductServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PaginatedResponse[MeasurementUnitRead]:
    await assert_any_tab_view(session, user, ("products", "materials", "purchases", "production", "sales"))
    return await service.list_units(pagination)


@router.post(
    "/measurement-units",
    response_model=MeasurementUnitRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_unit(
    data: MeasurementUnitCreate,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> MeasurementUnitRead:
    await _editor_or_materials(session, user)
    return await service.create_unit(data)


@router.patch("/measurement-units/{unit_id}", response_model=MeasurementUnitRead)
async def update_unit(
    unit_id: UUID,
    data: MeasurementUnitUpdate,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> MeasurementUnitRead:
    await _editor_or_materials(session, user)
    return await service.update_unit(unit_id, data)


@router.delete("/measurement-units/{unit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_unit(
    unit_id: UUID,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> None:
    await _editor_or_materials(session, user)
    await service.delete_unit(unit_id)


@router.post("/measurement-units/{unit_id}/replace", response_model=MeasurementUnitRead)
async def replace_unit(
    unit_id: UUID,
    data: ReplaceRequest,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> MeasurementUnitRead:
    await _editor_or_materials(session, user)
    return await service.replace_unit(unit_id, data)


@router.get("/product-categories", response_model=PaginatedResponse[ProductCategoryRead])
async def list_categories(
    service: ProductServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PaginatedResponse[ProductCategoryRead]:
    await _viewer(session, user)
    return await service.list_categories(pagination)


@router.post(
    "/product-categories",
    response_model=ProductCategoryRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_category(
    data: ProductCategoryCreate,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductCategoryRead:
    await _editor(session, user)
    return await service.create_category(data)


@router.patch("/product-categories/{category_id}", response_model=ProductCategoryRead)
async def update_category(
    category_id: UUID,
    data: ProductCategoryUpdate,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductCategoryRead:
    await _editor(session, user)
    return await service.update_category(category_id, data)


@router.delete("/product-categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category(
    category_id: UUID,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> None:
    await _editor(session, user)
    await service.delete_category(category_id)


@router.post("/product-categories/{category_id}/replace", response_model=ProductCategoryRead)
async def replace_category(
    category_id: UUID,
    data: ReplaceRequest,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductCategoryRead:
    await _editor(session, user)
    return await service.replace_category(category_id, data)


@router.get("/products/options", response_model=list[ProductOption])
async def product_options(
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    q: str | None = None,
) -> list[ProductOption]:
    await _viewer(session, user)
    return await service.options(q)


@router.get(
    "/products",
    response_model=PaginatedResponse[ProductRead],
    response_model_exclude_none=True,
)
async def list_products(
    service: ProductServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    q: str | None = None,
    brief: bool = False,
) -> PaginatedResponse[ProductRead]:
    role_name = await assert_tab_permission(session, user, "products", "view")
    return await service.list_products(
        pagination, query=q, show_prices=can_see_prices(role_name), brief=brief
    )


@router.get("/products/period-stats")
async def product_period_stats(
    session: PGSessionDep,
    user: CurrentUserDep,
    from_date: date = Query(...),
    to_date: date = Query(...),
) -> list[dict]:
    from app.api.routes.trading.trading_services import TradingService, role_name_for

    if to_date < from_date:
        raise HTTPException(status_code=400, detail="to_date must be on or after from_date")
    name = await role_name_for(session, user)
    await assert_tab_permission(session, user, "products", "view")
    return await TradingService(session).catalog_period(name, from_date, to_date)


@router.get("/products/activity", response_model=list[ProductActivityRead])
async def product_activity(
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    date_from: date = Query(...),
    date_to: date = Query(...),
) -> list[ProductActivityRead]:
    await _viewer(session, user)
    if date_from > date_to:
        raise HTTPException(status_code=400, detail="Start is after the end")
    return await service.activity(date_from, date_to)


@router.post(
    "/products",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
    response_model_exclude_none=True,
)
async def create_product(
    data: ProductCreate,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductRead:
    role_name = await _editor(session, user)
    return await service.create_product(data, show_prices=can_see_prices(role_name))


@router.get("/products/{product_id}/metrics", response_model=ItemRecordRead)
async def product_metrics(
    product_id: UUID,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ItemRecordRead:
    role_name = await _viewer(session, user)
    return await service.product_metrics(product_id, show_prices=can_see_prices(role_name))


@router.get(
    "/products/{product_id}",
    response_model=ProductRead,
    response_model_exclude_none=True,
)
async def get_product(
    product_id: UUID,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductRead:
    role_name = await _viewer(session, user)
    return await service.get_product(product_id, show_prices=can_see_prices(role_name))


@router.put("/products/{product_id}/route", response_model=list[RouteStepRead])
async def replace_route(
    product_id: UUID,
    data: RouteWrite,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> list[RouteStepRead]:
    await _editor(session, user)
    return await service.replace_route(product_id, data)


@router.get("/products/{product_id}/route", response_model=list[RouteStepRead])
async def get_route(
    product_id: UUID,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> list[RouteStepRead]:
    await _viewer(session, user)
    return await service.list_route(product_id)


@router.put("/products/{product_id}/recipe", response_model=list[ComponentRead])
async def replace_recipe(
    product_id: UUID,
    items: list[ComponentWrite],
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> list[ComponentRead]:
    await _editor(session, user)
    return await service.replace_recipe(product_id, items)


@router.get("/products/{product_id}/recipe", response_model=list[ComponentRead])
async def get_recipe(
    product_id: UUID,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> list[ComponentRead]:
    await _viewer(session, user)
    return await service.list_recipe(product_id)


@router.patch(
    "/products/{product_id}",
    response_model=ProductRead,
    response_model_exclude_none=True,
)
async def update_product(
    product_id: UUID,
    data: ProductUpdate,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductRead:
    role_name = await _editor(session, user)
    return await service.update_product(
        product_id, data, show_prices=can_see_prices(role_name)
    )


@router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: UUID,
    service: ProductServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> None:
    await _editor(session, user)
    await service.delete_product(product_id)
