from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ProductionJobCreate(BaseModel):
    product_id: UUID
    quantity: Decimal = Field(gt=0)
    notes: str | None = None
    estimated_minutes: int = Field(ge=1)
    operation_ids: list[UUID] | None = None
    source: str = "manual"
    source_id: UUID | None = None
    deadline: datetime | None = None
    assigned_user_id: UUID | None = None


class ProductionJobUpdate(BaseModel):
    quantity: Decimal | None = Field(default=None, gt=0)
    notes: str | None = None
    estimated_minutes: int | None = Field(default=None, ge=1)
    deadline: datetime | None = None
    assigned_user_id: UUID | None = None


PROBLEM_REASONS = (
    "machine down",
    "no material",
    "waiting for previous stage",
    "people short",
    "outside, not back",
    "other",
)
SCRAP_REASONS = (
    "cut wrong",
    "bend crack",
    "wrong angle",
    "weld defect",
    "scratch",
    "color reject",
    "pack damage",
    "other",
)


class StageWorkers(BaseModel):
    worker_id: UUID | None = None
    worker_name: str | None = Field(default=None, max_length=120)
    worker_ids: list[UUID] = Field(default_factory=list, max_length=3)


class SheetUse(BaseModel):
    input_id: UUID
    sheets_used: Decimal = Field(default=Decimal("0"), ge=0)
    remnant_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    remnant_size: str | None = Field(default=None, max_length=64)


class StageComplete(StageWorkers):
    polish_type: str | None = None
    notes: str | None = None
    quantity: Decimal | None = Field(default=None, ge=0)
    scrap_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    first_piece_ok: bool | None = None
    sheets: list[SheetUse] = Field(default_factory=list)


class StageScrap(StageWorkers):
    quantity: Decimal = Field(gt=0)
    reason: str


class StageProblem(BaseModel):
    reason: str
    note: str | None = None
    machine_id: UUID | None = None


class StageRevert(BaseModel):
    note: str = Field(min_length=3)


class RequirementLine(BaseModel):
    input_id: UUID
    planned_quantity: Decimal = Field(ge=0)


class RequirementUpdate(BaseModel):
    note: str = Field(min_length=3)
    inputs: list[RequirementLine] = Field(min_length=1)


class VarianceCreate(BaseModel):
    kind: str = Field(pattern="^(waste|extra_used|extra_made)$")
    item_name: str = Field(min_length=1, max_length=120)
    quantity: Decimal = Field(gt=0)
    note: str = Field(min_length=3)


class JobEvent(BaseModel):
    at: datetime
    user_name: str
    action: str
    stage: str | None = None
    detail: str
    worker: str | None = None


class VarianceRead(BaseModel):
    at: datetime
    user_name: str
    kind: str
    item_name: str
    quantity: str
    note: str
    stage: str | None = None


class InputActual(BaseModel):
    input_id: UUID
    actual_quantity: Decimal = Field(ge=0)
    wastage_quantity: Decimal = Field(default=Decimal("0"), ge=0)


class JobApprove(BaseModel):
    produced_quantity: Decimal = Field(ge=0)
    inputs: list[InputActual]
    note: str = ""
    staff_name: str = ""
    area: str | None = None


class JobCancel(BaseModel):
    reason: str = Field(min_length=3)
    produced_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    inputs: list[InputActual] = Field(default_factory=list)


class StageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    operation_id: UUID
    operation_name: str | None = None
    position: int
    assigned_user_id: UUID | None
    status: str
    polish_type: str | None
    notes: str | None
    worker_id: UUID | None = None
    worker_name: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    good_quantity: Decimal = Decimal("0")
    scrap_quantity: Decimal = Decimal("0")
    problem_reason: str | None = None
    problem_note: str | None = None
    problem_opened_at: datetime | None = None
    first_piece_ok: bool | None = None
    problem_machine_id: UUID | None = None
    problem_machine_name: str | None = None
    allows_send_out: bool = False
    standard_scrap_percent: Decimal | None = None
    finish_quantity: Decimal = Decimal("0")
    outside_quantity: Decimal = Decimal("0")
    sends: list["SendRead"] = Field(default_factory=list)


class SendRead(BaseModel):
    id: UUID
    supplier_id: UUID
    supplier_name: str
    quantity: Decimal
    sent_on: date
    good_quantity: Decimal
    rejected_quantity: Decimal
    still_out: Decimal
    weight_kg: Decimal | None = None
    returned_weight_kg: Decimal | None = None


class StageSendCreate(BaseModel):
    supplier_id: UUID
    quantity: Decimal = Field(gt=0)
    weight_kg: Decimal = Field(gt=0)
    sent_on: date | None = None


class StageReturn(BaseModel):
    send_id: UUID
    good_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    rejected_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    returned_weight_kg: Decimal = Field(ge=0)


class VendorOption(BaseModel):
    id: UUID
    name: str


StageRead.model_rebuild()


class InputRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID | None
    raw_material_id: UUID | None
    item_name: str | None = None
    planned_quantity: Decimal
    actual_quantity: Decimal | None
    wastage_quantity: Decimal
    available: Decimal | None = None
    kind: str | None = None
    taken_quantity: Decimal = Decimal("0")
    held_quantity: Decimal = Decimal("0")


class ProductionJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID
    product_name: str | None = None
    quantity: Decimal
    status: str
    notes: str | None
    estimated_minutes: int
    due_at: datetime | None
    started_at: datetime | None
    source: str
    overdue: bool = False
    current_operation_name: str | None = None
    produced_quantity: Decimal = Decimal("0")
    created_at: datetime | None = None
    created_by_name: str | None = None
    assigned_user_id: UUID | None = None
    assigned_user_name: str | None = None
    stages_done: int = 0
    stages_total: int = 0
    good_quantity: Decimal = Decimal("0")
    scrap_quantity: Decimal = Decimal("0")
    problem_reason: str | None = None


class ProductionJobDetail(ProductionJobRead):
    stages: list[StageRead]
    inputs: list[InputRead]
    cancellation_reason: str | None = None
    created_at: datetime | None = None
    created_by_name: str | None = None
    events: list[JobEvent] = Field(default_factory=list)
    variances: list[VarianceRead] = Field(default_factory=list)
    sheets_held: Decimal = Decimal("0")
    sheets_taken: Decimal = Decimal("0")
    remnant_returned: Decimal = Decimal("0")
    pieces_here: Decimal = Decimal("0")
