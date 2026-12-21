from uuid import UUID

from fastapi import APIRouter, status

from app.api.db_dependency import PGSessionDep
from app.api.dependencies import CurrentUserDep, ProductionServiceDep, assert_any_tab_view, assert_tab_permission
from app.api.routes.production.production_schemas import (
    JobApprove,
    JobCancel,
    ProductionJobCreate,
    ProductionJobDetail,
    ProductionJobRead,
    ProductionJobUpdate,
    RequirementUpdate,
    StageComplete,
    StageProblem,
    StageReturn,
    StageRevert,
    StageScrap,
    StageSendCreate,
    StageWorkers,
    VarianceCreate,
    VendorOption,
)
from app.api.routes.user.user_model import Role
from app.api.schemas.pagination import PaginatedResponse, PaginationDep
from app.api.security.permissions import (
    APPROVE_JOBS,
    EDIT_INVENTORY,
    VIEW_ASSIGNED_WORK,
    forbid,
    role_has,
)

router = APIRouter(prefix="/production-jobs", tags=["production"])


async def _role(session: PGSessionDep, user: CurrentUserDep) -> str:
    role = await session.get(Role, user.role_id)
    return role.role_name if role else ""


async def _floor_write(session: PGSessionDep, user: CurrentUserDep) -> None:
    from app.api.security.permissions import effective_tab_permissions, tab_allows

    name = await _role(session, user)
    permissions = effective_tab_permissions(user.tab_permissions, name)
    if not (tab_allows(permissions, "production", "edit") or tab_allows(permissions, "staff", "edit")):
        forbid()


@router.get("/", response_model=PaginatedResponse[ProductionJobRead])
async def list_jobs(
    service: ProductionServiceDep,
    pagination: PaginationDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> PaginatedResponse[ProductionJobRead]:
    await assert_any_tab_view(session, user, ("production", "staff", "accountant"))
    return await service.list_jobs(pagination, user)


@router.get("/vendors", response_model=list[VendorOption])
async def list_vendors(
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> list[VendorOption]:
    await assert_any_tab_view(session, user, ("production", "staff"))
    return await service.list_vendors()


@router.post("/", response_model=ProductionJobDetail, status_code=status.HTTP_201_CREATED)
async def create_job(
    data: ProductionJobCreate,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    await assert_tab_permission(session, user, "production", "edit")
    return await service.create_job(data, user)


@router.patch("/{job_id}", response_model=ProductionJobDetail)
async def update_job(
    job_id: UUID,
    data: ProductionJobUpdate,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    if name != "super_admin":
        forbid()
    await assert_tab_permission(session, user, "production", "edit")
    return await service.update_job(job_id, data, user)


@router.get("/{job_id}", response_model=ProductionJobDetail)
async def get_job(
    job_id: UUID,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    await assert_any_tab_view(session, user, ("production", "staff", "accountant"))
    return await service.get_job(job_id, user)


@router.post("/{job_id}/start", response_model=ProductionJobDetail)
async def start_job(
    job_id: UUID,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await _floor_write(session, user)
    return await service.start_job(job_id, user)


@router.post("/{job_id}/stages/{stage_id}/start", response_model=ProductionJobDetail)
async def start_stage(
    job_id: UUID,
    stage_id: UUID,
    data: StageWorkers,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await _floor_write(session, user)
    return await service.start_stage(job_id, stage_id, data, user)


@router.post("/{job_id}/stages/{stage_id}/complete", response_model=ProductionJobDetail)
async def complete_stage(
    job_id: UUID,
    stage_id: UUID,
    data: StageComplete,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await _floor_write(session, user)
    return await service.complete_stage(job_id, stage_id, data, user)


@router.post("/{job_id}/stages/{stage_id}/send", response_model=ProductionJobDetail)
async def send_stage(
    job_id: UUID,
    stage_id: UUID,
    data: StageSendCreate,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await _floor_write(session, user)
    return await service.send_out(job_id, stage_id, data, user)


@router.post("/{job_id}/stages/{stage_id}/return", response_model=ProductionJobDetail)
async def return_stage(
    job_id: UUID,
    stage_id: UUID,
    data: StageReturn,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await _floor_write(session, user)
    return await service.come_back(job_id, stage_id, data, user)


@router.post("/{job_id}/stages/{stage_id}/scrap", response_model=ProductionJobDetail)
async def scrap_stage(
    job_id: UUID,
    stage_id: UUID,
    data: StageScrap,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await _floor_write(session, user)
    return await service.record_scrap(job_id, stage_id, data, user)


@router.post("/{job_id}/stages/{stage_id}/problem", response_model=ProductionJobDetail)
async def problem_stage(
    job_id: UUID,
    stage_id: UUID,
    data: StageProblem,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await _floor_write(session, user)
    return await service.set_problem(job_id, stage_id, data, user)


@router.post("/{job_id}/stages/{stage_id}/problem/clear", response_model=ProductionJobDetail)
async def clear_stage_problem(
    job_id: UUID,
    stage_id: UUID,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await _floor_write(session, user)
    return await service.clear_problem(job_id, stage_id, user)


@router.post("/{job_id}/revert", response_model=ProductionJobDetail)
async def revert_stage(
    job_id: UUID,
    data: StageRevert,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await assert_any_tab_view(session, user, ("production", "staff", "accountant"))
    return await service.revert_stage(job_id, data, user)


@router.post("/{job_id}/requirements", response_model=ProductionJobDetail)
async def update_requirements(
    job_id: UUID,
    data: RequirementUpdate,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await assert_tab_permission(session, user, "accountant", "edit")
    return await service.update_requirements(job_id, data, user)


@router.post("/{job_id}/variances", response_model=ProductionJobDetail)
async def log_variance(
    job_id: UUID,
    data: VarianceCreate,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await assert_any_tab_view(session, user, ("production", "staff", "accountant"))
    return await service.log_variance(job_id, data, user)


@router.post("/{job_id}/approve", response_model=ProductionJobDetail)
async def approve_job(
    job_id: UUID,
    data: JobApprove,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await assert_tab_permission(session, user, "accountant", "edit")
    return await service.approve(job_id, data, user)


@router.post("/{job_id}/cancel", response_model=ProductionJobDetail)
async def cancel_job(
    job_id: UUID,
    data: JobCancel,
    service: ProductionServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
) -> ProductionJobDetail:
    name = await _role(session, user)
    await assert_any_tab_view(session, user, ("production", "accountant"))
    return await service.cancel(job_id, data, user)
