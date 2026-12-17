from datetime import datetime

from pydantic import BaseModel, Field


class WardIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_-]{2,20}$")
    name: str = Field(max_length=120)
    ward_type: str = Field(pattern="^(general|icu|private|pediatric|maternity)$")
    floor: int = Field(default=1, ge=0, le=50)


class BedOut(BaseModel):
    id: str
    ward_id: str
    label: str
    status: str
    model_config = {"from_attributes": True}


class WardOut(WardIn):
    id: str
    beds: list[BedOut] = []
    model_config = {"from_attributes": True}


class BedsIn(BaseModel):
    labels: list[str] = Field(min_length=1, max_length=100)


class BedStatus(BaseModel):
    status: str = Field(pattern="^(available|cleaning|maintenance)$")


class AdmissionIn(BaseModel):
    patient_id: str
    bed_id: str
    attending_doctor_id: str | None = None
    reason: str | None = Field(default=None, max_length=200)
    expected_discharge: datetime | None = None


class TransferIn(BaseModel):
    to_bed_id: str


class AdmissionOut(BaseModel):
    id: str
    patient_id: str
    bed_id: str
    ward_id: str
    attending_doctor_id: str | None
    reason: str | None
    status: str
    admitted_at: datetime
    expected_discharge: datetime | None
    discharged_at: datetime | None
    model_config = {"from_attributes": True}


class WardOccupancy(BaseModel):
    ward_id: str
    ward_code: str
    ward_name: str
    ward_type: str
    total: int
    occupied: int
    available: int
    cleaning: int
    maintenance: int
    occupancy_ratio: float


class Occupancy(BaseModel):
    total_beds: int
    occupied: int
    available: int
    occupancy_ratio: float
    wards: list[WardOccupancy]
