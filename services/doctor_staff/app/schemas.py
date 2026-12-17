from datetime import date, datetime, time

from pydantic import BaseModel, Field, model_validator

STAFF_KINDS = ("doctor", "nurse", "lab_technician", "pharmacist", "receptionist", "billing_officer")


class DepartmentIn(BaseModel):
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Z0-9_]+$")
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    location: str | None = Field(default=None, max_length=80)


class DepartmentOut(DepartmentIn):
    id: str
    active: bool
    model_config = {"from_attributes": True}


class StaffIn(BaseModel):
    kind: str
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    department_id: str | None = None
    specialty: str | None = Field(default=None, max_length=120)
    qualification: str | None = Field(default=None, max_length=120)
    registration_number: str | None = Field(default=None, max_length=40)
    consultation_fee: float | None = Field(default=None, ge=0)
    work_email: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def _kind(self):
        if self.kind not in STAFF_KINDS:
            raise ValueError(f"kind must be one of {STAFF_KINDS}")
        if self.kind == "doctor" and not self.department_id:
            raise ValueError("doctors need a department")
        return self


class StaffUpdate(BaseModel):
    department_id: str | None = None
    specialty: str | None = Field(default=None, max_length=120)
    consultation_fee: float | None = Field(default=None, ge=0)
    active: bool | None = None


class StaffOut(BaseModel):
    id: str
    kind: str
    first_name: str
    last_name: str
    department_id: str | None
    specialty: str | None
    qualification: str | None
    consultation_fee: float | None
    active: bool
    model_config = {"from_attributes": True}


class ScheduleEntry(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time
    slot_minutes: int = Field(default=15, ge=5, le=120)

    @model_validator(mode="after")
    def _order(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class ScheduleOut(ScheduleEntry):
    id: str
    model_config = {"from_attributes": True}


class GenerateSlots(BaseModel):
    from_date: date
    days: int = Field(default=7, ge=1, le=60)
    doctor_id: str | None = None


class SlotOut(BaseModel):
    id: str
    doctor_id: str
    department_id: str
    start_at: datetime
    end_at: datetime
    status: str
    appointment_id: str | None = None
    model_config = {"from_attributes": True}


class SlotWithDoctor(SlotOut):
    doctor_name: str
    department_code: str
    department_name: str


class BlockSlot(BaseModel):
    reason: str = Field(min_length=3, max_length=120)
