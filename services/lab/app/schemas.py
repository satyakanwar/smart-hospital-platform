from datetime import datetime

from pydantic import BaseModel, Field


class TestIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{1,16}$")
    name: str = Field(max_length=120)
    test_group: str = Field(max_length=40)
    unit: str = Field(max_length=20)
    ref_low: float | None = None
    ref_high: float | None = None
    critical_low: float | None = None
    critical_high: float | None = None
    price: float = Field(default=0, ge=0)
    turnaround_minutes: int = Field(default=120, ge=1)
    specimen: str = "blood"


class TestOut(TestIn):
    model_config = {"from_attributes": True}


class ResultIn(BaseModel):
    test_code: str
    value: float


class ResultsIn(BaseModel):
    results: list[ResultIn] = Field(min_length=1, max_length=40)


class ResultOut(BaseModel):
    id: str
    test_code: str
    test_name: str
    value: float
    unit: str
    ref_low: float | None
    ref_high: float | None
    flag: str
    critical: bool
    entered_at: datetime
    model_config = {"from_attributes": True}


class OrderOut(BaseModel):
    id: str
    patient_id: str
    encounter_id: str | None
    ordering_doctor_id: str
    tests: list[str]
    priority: str
    status: str
    ordered_at: datetime
    collected_at: datetime | None
    resulted_at: datetime | None
    released_to_patient: bool
    results: list[ResultOut] = []
    model_config = {"from_attributes": True}


class AlertOut(BaseModel):
    id: str
    order_id: str
    patient_id: str
    doctor_id: str
    test_code: str
    flag: str
    status: str
    detected_at: datetime
    acknowledged_at: datetime | None
    late: bool
    model_config = {"from_attributes": True}


class LabStats(BaseModel):
    pending: int
    resulted_today: int
    avg_turnaround_minutes: float | None
    turnaround_by_group: dict[str, float]
    critical_alerts: dict[str, int]
