from datetime import datetime

from pydantic import BaseModel, Field


class TariffIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{2,40}$")
    description: str = Field(max_length=160)
    category: str = Field(pattern="^(consultation|lab|pharmacy|bed|procedure)$")
    amount: float = Field(ge=0)
    insurance_covered: bool = True


class TariffOut(TariffIn):
    model_config = {"from_attributes": True}


class ChargeOut(BaseModel):
    id: str
    patient_id: str
    encounter_id: str | None
    admission_id: str | None
    category: str
    code: str
    description: str
    quantity: float
    unit_price: float
    amount: float
    insurance_covered: bool
    status: str
    created_at: datetime
    model_config = {"from_attributes": True}


class InvoiceCreate(BaseModel):
    patient_id: str
    encounter_id: str | None = None
    admission_id: str | None = None
    discount: float = Field(default=0, ge=0)


class PaymentIn(BaseModel):
    amount: float = Field(gt=0)
    method: str = Field(pattern="^(cash|card|upi|insurance)$")
    reference: str | None = Field(default=None, max_length=80)


class PaymentOut(PaymentIn):
    id: str
    received_at: datetime
    model_config = {"from_attributes": True}


class InvoiceOut(BaseModel):
    id: str
    invoice_number: str
    patient_id: str
    type: str
    encounter_id: str | None
    admission_id: str | None
    status: str
    subtotal: float
    tax: float
    discount: float
    total: float
    amount_paid: float
    balance: float
    issued_at: datetime
    lines: list[ChargeOut]
    payments: list[PaymentOut]
    model_config = {"from_attributes": True}


class PrecheckIn(BaseModel):
    invoice_id: str
    documents: list[str] = Field(default_factory=list, max_length=20)


class ClaimOut(BaseModel):
    id: str
    invoice_id: str
    patient_id: str
    insurer: str | None
    status: str
    documents: list[str]
    findings: list[dict]
    ready: bool
    claimed_amount: float
    insurer_reference: str | None
    insurer_decision: str | None
    prechecked_at: datetime
    submitted_at: datetime | None
    model_config = {"from_attributes": True}


class BillingStats(BaseModel):
    invoices_today: int
    revenue_today: float
    collected_today: float
    outstanding: float
    by_type: dict[str, int]
    claims_by_status: dict[str, int]
