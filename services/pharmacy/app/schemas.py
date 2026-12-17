from datetime import date, datetime

from pydantic import BaseModel, Field


class DrugIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{2,32}$")
    name: str = Field(max_length=120)
    generic_name: str = Field(max_length=120)
    drug_class: str = Field(max_length=80)
    form: str = Field(max_length=32)
    strength: str = Field(max_length=32)
    dose_unit: str = Field(max_length=16)
    max_daily_dose: float | None = Field(default=None, gt=0)
    unit_price: float = Field(ge=0)
    reorder_level: int = Field(default=50, ge=0)


class DrugOut(DrugIn):
    on_hand: int
    model_config = {"from_attributes": True}


class InteractionIn(BaseModel):
    drug_a: str = Field(max_length=120)
    drug_b: str = Field(max_length=120)
    severity: str = Field(pattern="^(minor|moderate|major)$")
    description: str = Field(max_length=300)
    source: str = Field(max_length=160)


class StockReceive(BaseModel):
    drug_code: str
    batch_no: str = Field(max_length=40)
    quantity: int = Field(gt=0, le=100000)
    expiry_date: date


class StockLevel(BaseModel):
    drug_code: str
    name: str
    on_hand: int
    reorder_level: int
    below_reorder: bool
    nearest_expiry: date | None


class CheckItem(BaseModel):
    drug_code: str
    dose_amount: float = Field(default=0, ge=0)
    frequency_per_day: int = Field(default=1, ge=1, le=12)
    quantity: int = Field(default=0, ge=0)


class CheckRequest(BaseModel):
    items: list[CheckItem] = Field(min_length=1, max_length=20)
    allergies: list[dict] = Field(default_factory=list)
    patient_id: str | None = None


class Warning(BaseModel):
    type: str
    severity: str
    drug_code: str
    message: str
    source: str


class QueueOut(BaseModel):
    prescription_id: str
    patient_id: str
    prescriber_id: str
    items: list[dict]
    status: str
    safety_warnings: list[Warning]
    received_at: datetime
    verified_by: str | None
    verified_at: datetime | None
    override_reason: str | None
    dispensed_at: datetime | None
    model_config = {"from_attributes": True}


class VerifyRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    override_reason: str | None = Field(default=None, min_length=5, max_length=300)


class PharmacyStats(BaseModel):
    pending_verification: int
    verified_waiting: int
    dispensed_today: int
    low_stock: list[StockLevel]
