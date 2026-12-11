from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class OperationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str | None = None
    default_scrap_percent: Decimal = Field(default=Decimal("5"), ge=0, le=100)


class OperationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    default_scrap_percent: Decimal | None = Field(default=None, ge=0, le=100)


class OperationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    default_scrap_percent: Decimal = Decimal("5")


class UserOperationCreate(BaseModel):
    operation_id: UUID
    user_id: UUID


class UserOperationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    operation_id: UUID
    user_id: UUID
