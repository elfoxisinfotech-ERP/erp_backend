from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel


class LedgerRowRead(BaseModel):
    paid_on: date
    paid_at: datetime | None = None
    transaction_id: str
    party: str
    name: str
    gst_number: str
    side: str
    amount: Decimal
    outstanding: Decimal
    status: str


class LedgerRead(BaseModel):
    rows: list[LedgerRowRead]
