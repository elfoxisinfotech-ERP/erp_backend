from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query

from app.api.db_dependency import PGSessionDep
from app.api.dependencies import CurrentUserDep, LedgerServiceDep, assert_tab_permission
from app.api.routes.ledger.ledger_schemas import LedgerRead, LedgerRowRead
from app.api.routes.user.user_model import Role
from app.api.security.permissions import can_see_prices, forbid
from app.config import auth_settings

router = APIRouter(tags=["payments"])


@router.get("/payments/ledger", response_model=LedgerRead)
async def payment_ledger(
    service: LedgerServiceDep,
    session: PGSessionDep,
    user: CurrentUserDep,
    book: str = Query("gst", pattern=r"^(gst|non_gst)$"),
    duration: str = Query("all", pattern=r"^(all|month|days7|days30|custom)$"),
    range_start: date | None = Query(None, alias="from"),
    range_end: date | None = Query(None, alias="to"),
    sort: str = Query("date", pattern=r"^(date|name|outstanding|oldest)$"),
) -> LedgerRead:
    await assert_tab_permission(session, user, "payments", "view")
    role = await session.get(Role, user.role_id)
    if not can_see_prices(role.role_name if role else None):
        forbid()
    zone = ZoneInfo(auth_settings.APP_TIMEZONE)
    today = datetime.now(zone).date()
    try:
        lines = await service.read(
            book=book,
            duration=duration,
            range_start=range_start,
            range_end=range_end,
            sort=sort,
            today=today,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return LedgerRead(
        rows=[
            LedgerRowRead(
                paid_on=line.paid_on,
                paid_at=line.paid_at,
                transaction_id=line.transaction_id,
                party=line.party,
                name=line.name,
                gst_number=line.gst_number,
                side=line.side,
                amount=line.amount,
                outstanding=line.outstanding,
                status=line.status,
            )
            for line in lines
        ]
    )
