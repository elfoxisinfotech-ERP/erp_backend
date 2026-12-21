from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUserDep, PGSessionDep, assert_tab_permission
from app.api.routes.attendance.attendance_schemas import AttendanceRead
from app.api.routes.attendance.attendance_services import month_attendance

router = APIRouter(prefix="/attendance", tags=["attendance"])


@router.get("", response_model=list[AttendanceRead])
async def list_attendance(
    session: PGSessionDep,
    user: CurrentUserDep,
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
) -> list[AttendanceRead]:
    await assert_tab_permission(session, user, "users", "view")
    return await month_attendance(session, year, month)
