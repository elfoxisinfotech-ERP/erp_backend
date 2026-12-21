from fastapi import APIRouter

from app.api.db_dependency import PGSessionDep
from app.api.dependencies import CurrentUserDep, SettingsServiceDep, assert_tab_permission
from app.api.routes.settings.settings_schemas import CompanyRead, CompanyUpdate
from app.api.routes.user.user_model import Role
from app.api.security.permissions import MANAGE_COMPANY, forbid, role_has

router = APIRouter(tags=["settings"])


@router.get("/company", response_model=CompanyRead)
async def get_company(
    service: SettingsServiceDep, session: PGSessionDep, user: CurrentUserDep
) -> CompanyRead:
    await assert_tab_permission(session, user, "settings", "view")
    return await service.get_company()


@router.patch("/company", response_model=CompanyRead)
async def update_company(
    data: CompanyUpdate,
    service: SettingsServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> CompanyRead:
    await assert_tab_permission(session, user, "settings", "edit")
    return await service.update_company(data)
