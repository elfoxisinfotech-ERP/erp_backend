from decimal import Decimal

from sqlalchemy import Numeric, Text
from sqlmodel import Field

from app.db.base import Entity


class CompanySettings(Entity, table=True):
    __tablename__ = "company_settings"

    company_name: str = Field(default="Sai Daya Steel", max_length=255, nullable=False)
    gstin: str = Field(default="", max_length=20, nullable=False)
    state: str = Field(default="", max_length=80, nullable=False)
    address: str = Field(default="", sa_type=Text, nullable=False)
    delivery_charge: Decimal = Field(default=Decimal("0"), sa_type=Numeric(12, 2), nullable=False)
    invoice_prefix: str = Field(default="INV", max_length=16, nullable=False)
    phone: str = Field(default="", max_length=20, nullable=False)
    email: str = Field(default="", max_length=255, nullable=False)
    state_code: str = Field(default="", max_length=2, nullable=False)
    short_code: str = Field(default="", max_length=16, nullable=False)
    bank_name: str = Field(default="", max_length=80, nullable=False)
    bank_account: str = Field(default="", max_length=32, nullable=False)
    bank_branch_ifsc: str = Field(default="", max_length=80, nullable=False)
    jurisdiction_state: str = Field(default="", max_length=80, nullable=False)
    invoice_triplicate: bool = Field(default=False, nullable=False)
    show_bank_on_nontax: bool = Field(default=False, nullable=False)
    logo_url: str = Field(default="", max_length=255, nullable=False)
