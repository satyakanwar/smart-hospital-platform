from datetime import date, datetime

from pydantic import BaseModel, Field


class BookRequest(BaseModel):
    slot_id: str
    patient_id: str | None = Field(default=None, description="Required for reception; patients book for themselves")
    reason: str | None = Field(default=None, max_length=200)
    channel: str | None = Field(default=None, pattern="^(portal|reception|agent)$")


class RescheduleRequest(BaseModel):
    new_slot_id: str


class CancelRequest(BaseModel):
    reason: str = Field(default="patient request", max_length=120)


class AppointmentOut(BaseModel):
    id: str
    patient_id: str
    doctor_id: str
    doctor_name: str
    department_id: str
    department_code: str
    slot_id: str
    start_at: datetime
    end_at: datetime
    status: str
    channel: str
    visit_type: str
    reason: str | None
    checked_in_at: datetime | None
    consultation_started_at: datetime | None
    completed_at: datetime | None
    cancelled_reason: str | None
    model_config = {"from_attributes": True}


class WaitlistIn(BaseModel):
    department_code: str = Field(min_length=2, max_length=20)
    doctor_id: str | None = None
    preferred_date: date | None = None
    patient_id: str | None = None


class WaitlistOut(BaseModel):
    id: str
    patient_id: str
    department_code: str
    doctor_id: str | None
    preferred_date: date | None
    status: str
    offered_slot_id: str | None
    model_config = {"from_attributes": True}


class DayStats(BaseModel):
    date: date
    total: int
    by_status: dict[str, int]
    by_channel: dict[str, int]
    by_department: dict[str, int]
    no_show_rate: float
    avg_wait_minutes: float | None
    waiting_now: int
