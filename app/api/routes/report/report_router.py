from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from app.api.db_dependency import PGSessionDep
from app.api.dependencies import CurrentUserDep, ReportServiceDep, assert_tab_permission
from app.api.routes.inventory.inventory_services import InventoryService, movement_visible
from app.api.routes.report.report_schemas import DashboardRead, PlannerRead, ProductionReport, SalesReport, ShopReport
from app.api.routes.user.user_model import Role
from app.api.security.permissions import VIEW_FINANCIALS, VIEW_REPORTS, can_see_prices, forbid, role_has

router = APIRouter(tags=["reports"])
_IST = ZoneInfo("Asia/Kolkata")


def _ledger_bounds(
    start_day: date | None,
    end_day: date | None,
) -> tuple[datetime | None, datetime | None]:
    if start_day is None and end_day is None:
        return None, None
    first = end_day if start_day is None else start_day
    last = start_day if end_day is None else end_day
    if first > last:
        raise HTTPException(status_code=400, detail="Ledger start is after the end")
    start = datetime(first.year, first.month, first.day, tzinfo=_IST)
    end = datetime(last.year, last.month, last.day, tzinfo=_IST) + timedelta(days=1)
    return start, end


async def _role(session: PGSessionDep, user: CurrentUserDep) -> str:
    return await assert_tab_permission(session, user, "reports", "view")


@router.get("/dashboard", response_model=DashboardRead)
async def dashboard(
    service: ReportServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    period: str = Query("today", pattern=r"^(today|yesterday|week|days7|month|days30|year)$"),
    stock_sort: str = Query("qty", pattern=r"^(qty|price|each)$"),
) -> DashboardRead:
    await assert_tab_permission(session, user, "dashboard", "view")
    return await service.dashboard(user, period, stock_sort)


@router.get("/reports/ca-export")
async def ca_export(
    service: ReportServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    kind: str = Query(..., pattern=r"^(sales|purchases)$"),
) -> Response:
    role = await session.get(Role, user.role_id)
    if not role_has(role.role_name if role else "", VIEW_FINANCIALS):
        forbid()
    payload, filename = await service.ca_pdf(month, kind)
    return Response(
        content=payload,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/reports/planner", response_model=PlannerRead, response_model_exclude_none=True)
async def planner_report(
    service: ReportServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    period: str = Query("today", pattern=r"^(today|yesterday|week|days7|month|days30|year)$"),
) -> PlannerRead:
    await _role(session, user)
    return await service.planner(user, period)


@router.get("/reports/shop", response_model=ShopReport, response_model_exclude_none=True)
async def shop_report(
    service: ReportServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    period: str = Query("today", pattern=r"^(today|yesterday|week|days7|month|days30|year)$"),
) -> ShopReport:
    await _role(session, user)
    return await service.shop_report(user, period)


@router.get("/reports/sales", response_model=SalesReport, response_model_exclude_none=True)
async def sales_report(
    service: ReportServiceDep, session: PGSessionDep, user: CurrentUserDep
) -> SalesReport:
    await _role(session, user)
    return await service.sales_report(user)


@router.get("/reports/production", response_model=ProductionReport)
async def production_report(
    service: ReportServiceDep, session: PGSessionDep, user: CurrentUserDep
) -> ProductionReport:
    name = await _role(session, user)
    if name == "staff":
        forbid()
    return await service.production_report()


@router.get("/reports/inventory/holds")
async def inventory_holds(
    service: ReportServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    kind: str = Query(...),
    id: UUID = Query(...),
) -> list[dict]:
    await _role(session, user)
    if kind not in {"product", "raw_material"}:
        raise HTTPException(status_code=400, detail="kind must be product or raw_material")
    return await service.inventory_holds(kind, id)


@router.get("/reports/inventory")
async def inventory_report(
    service: ReportServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    product_id: UUID | None = None,
    raw_material_id: UUID | None = None,
    user_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    name = await _role(session, user)
    start, end = _ledger_bounds(date_from, date_to)
    movements = await InventoryService(session).list_movements(
        product_id=product_id,
        raw_material_id=raw_material_id,
        user_id=user_id,
        start=start,
        end=end,
    )
    return {
        "stock": await service.inventory_rows(),
        "movements": [
            movement_visible(row, prices=can_see_prices(name) or role_has(name, VIEW_FINANCIALS))
            for row in movements
        ],
    }
