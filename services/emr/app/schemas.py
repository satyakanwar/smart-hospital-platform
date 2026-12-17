from datetime import datetime

from pydantic import BaseModel, Field


class _ORM(BaseModel):
    model_config = {"from_attributes": True}


class EncounterCreate(BaseModel):
    patient_id: str
    appointment_id: str | None = None
    type: str = Field(default="opd", pattern="^(opd|ipd|emergency)$")
    department_code: str | None = Field(default=None, max_length=20)
    chief_complaint: str | None = Field(default=None, max_length=300)


class VitalsIn(BaseModel):
    encounter_id: str | None = None
    temperature_c: float | None = Field(default=None, ge=30, le=45)
    pulse_bpm: int | None = Field(default=None, ge=20, le=250)
    resp_rate: int | None = Field(default=None, ge=4, le=80)
    bp_systolic: int | None = Field(default=None, ge=50, le=260)
    bp_diastolic: int | None = Field(default=None, ge=20, le=160)
    spo2: int | None = Field(default=None, ge=40, le=100)
    weight_kg: float | None = Field(default=None, ge=0.3, le=400)
    height_cm: float | None = Field(default=None, ge=20, le=250)
    pain_score: int | None = Field(default=None, ge=0, le=10)


class VitalsOut(VitalsIn, _ORM):
    id: str
    patient_id: str
    recorded_by_role: str
    recorded_at: datetime


class NoteIn(BaseModel):
    note_type: str = Field(pattern="^(consultation|progress|nursing|triage)$")
    content: str = Field(min_length=1, max_length=20000)


class SummaryIn(BaseModel):
    """An AI-drafted summary that a doctor has reviewed and approved (L2)."""
    note_type: str = Field(pattern="^(encounter_summary|discharge_summary|result_explanation)$")
    content: str = Field(min_length=1, max_length=20000)
    visible_to_patient: bool = False


class NoteAmend(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    reason: str = Field(min_length=3, max_length=200)


class AmendmentOut(_ORM):
    previous_content: str
    previous_version: int
    reason: str
    amended_by: str
    amended_at: datetime


class NoteOut(_ORM):
    id: str
    encounter_id: str
    note_type: str
    content: str
    author_role: str
    source: str
    approved_by: str | None
    visible_to_patient: bool
    version: int
    created_at: datetime
    updated_at: datetime


class NoteWithHistory(NoteOut):
    amendments: list[AmendmentOut] = []


class DiagnosisIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z][0-9]{2}(\.[0-9A-Z]{1,4})?$")
    description: str = Field(min_length=2, max_length=200)
    kind: str = Field(default="provisional", pattern="^(provisional|final)$")


class DiagnosisOut(DiagnosisIn, _ORM):
    id: str
    recorded_at: datetime


class AllergyIn(BaseModel):
    substance: str = Field(min_length=2, max_length=120)
    reaction: str | None = Field(default=None, max_length=200)
    severity: str = Field(pattern="^(mild|moderate|severe)$")


class AllergyOut(AllergyIn, _ORM):
    id: str
    status: str
    recorded_at: datetime


class LabOrderIn(BaseModel):
    tests: list[str] = Field(min_length=1, max_length=20)
    priority: str = Field(default="routine", pattern="^(routine|urgent|stat)$")


class LabOrderOut(_ORM):
    id: str
    encounter_id: str
    patient_id: str
    tests: list[str]
    priority: str
    status: str
    abnormal: bool | None
    critical: bool
    ordered_at: datetime
    resulted_at: datetime | None


class RxItemIn(BaseModel):
    drug_code: str = Field(max_length=32)
    drug_name: str = Field(max_length=120)
    dose_amount: float = Field(gt=0)
    dose_unit: str = Field(max_length=16)
    route: str = Field(default="oral", max_length=20)
    frequency_per_day: int = Field(ge=1, le=12)
    duration_days: int = Field(ge=1, le=365)
    quantity: int = Field(ge=1, le=1000)
    instructions: str | None = Field(default=None, max_length=200)


class PrescriptionIn(BaseModel):
    items: list[RxItemIn] = Field(min_length=1, max_length=20)


class RxItemOut(RxItemIn, _ORM):
    id: str


class PrescriptionOut(_ORM):
    id: str
    encounter_id: str
    patient_id: str
    prescriber_id: str
    status: str
    issued_at: datetime
    dispensed_at: datetime | None
    items: list[RxItemOut]


class EncounterOut(_ORM):
    id: str
    patient_id: str
    appointment_id: str | None
    admission_id: str | None
    doctor_id: str | None
    department_code: str | None
    type: str
    status: str
    chief_complaint: str | None
    opened_at: datetime
    closed_at: datetime | None


class EncounterDetail(EncounterOut):
    notes: list[NoteOut] = []
    diagnoses: list[DiagnosisOut] = []
    vitals: list[VitalsOut] = []
    lab_orders: list[LabOrderOut] = []
    prescriptions: list[PrescriptionOut] = []


class PatientSummaryOut(BaseModel):
    patient_id: str
    allergies: list[AllergyOut]
    diagnoses: list[DiagnosisOut]
    recent_encounters: list[EncounterOut]
    prescriptions: list[PrescriptionOut]
    lab_orders: list[LabOrderOut]
    latest_vitals: VitalsOut | None
    shared_notes: list[NoteOut]
