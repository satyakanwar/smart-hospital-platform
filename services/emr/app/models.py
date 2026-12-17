from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sh_common.db import Base, IdMixin, TimestampMixin, utcnow


class PatientChart(Base):
    """Created from PatientRegistered: the EMR only accepts records for patients it has heard of."""
    __tablename__ = "patient_charts"
    patient_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    mrn: Mapped[str | None] = mapped_column(String(20))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Encounter(IdMixin, TimestampMixin, Base):
    __tablename__ = "encounters"
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    appointment_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    admission_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    doctor_id: Mapped[str | None] = mapped_column(String(36), index=True)
    department_code: Mapped[str | None] = mapped_column(String(20))
    type: Mapped[str] = mapped_column(String(16), nullable=False)  # opd, ipd, emergency
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)
    chief_complaint: Mapped[str | None] = mapped_column(String(300))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[list["ClinicalNote"]] = relationship(lazy="selectin", order_by="ClinicalNote.created_at")
    diagnoses: Mapped[list["Diagnosis"]] = relationship(lazy="selectin")
    vitals: Mapped[list["Vitals"]] = relationship(lazy="selectin", order_by="Vitals.recorded_at")
    lab_orders: Mapped[list["LabOrder"]] = relationship(lazy="selectin")
    prescriptions: Mapped[list["Prescription"]] = relationship(lazy="selectin")


class Vitals(IdMixin, Base):
    __tablename__ = "vitals"
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    encounter_id: Mapped[str | None] = mapped_column(ForeignKey("encounters.id"))
    temperature_c: Mapped[float | None] = mapped_column(Float)
    pulse_bpm: Mapped[int | None] = mapped_column(Integer)
    resp_rate: Mapped[int | None] = mapped_column(Integer)
    bp_systolic: Mapped[int | None] = mapped_column(Integer)
    bp_diastolic: Mapped[int | None] = mapped_column(Integer)
    spo2: Mapped[int | None] = mapped_column(Integer)
    weight_kg: Mapped[float | None] = mapped_column(Float)
    height_cm: Mapped[float | None] = mapped_column(Float)
    pain_score: Mapped[int | None] = mapped_column(Integer)
    recorded_by: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ClinicalNote(IdMixin, Base):
    __tablename__ = "clinical_notes"
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    note_type: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    author_sub: Mapped[str] = mapped_column(String(64), nullable=False)
    author_role: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(16), default="manual", nullable=False)  # manual | ai_approved
    approved_by: Mapped[str | None] = mapped_column(String(64))
    visible_to_patient: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    amendments: Mapped[list["NoteAmendment"]] = relationship(lazy="selectin", order_by="NoteAmendment.amended_at")


class NoteAmendment(IdMixin, Base):
    __tablename__ = "note_amendments"
    note_id: Mapped[str] = mapped_column(ForeignKey("clinical_notes.id"), nullable=False, index=True)
    previous_content: Mapped[str] = mapped_column(Text, nullable=False)
    previous_version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    amended_by: Mapped[str] = mapped_column(String(64), nullable=False)
    amended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Diagnosis(IdMixin, Base):
    __tablename__ = "diagnoses"
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="provisional", nullable=False)
    recorded_by: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Allergy(IdMixin, Base):
    __tablename__ = "allergies"
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    substance: Mapped[str] = mapped_column(String(120), nullable=False)
    reaction: Mapped[str | None] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    recorded_by: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LabOrder(IdMixin, Base):
    __tablename__ = "lab_orders"
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ordering_doctor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    tests: Mapped[list] = mapped_column(JSON, nullable=False)
    priority: Mapped[str] = mapped_column(String(10), default="routine", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ordered", nullable=False)
    abnormal: Mapped[bool | None] = mapped_column(Boolean)
    critical: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    result_ref: Mapped[str | None] = mapped_column(String(64))
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resulted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Prescription(IdMixin, Base):
    __tablename__ = "prescriptions"
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    prescriber_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="issued", nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    dispensed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items: Mapped[list["PrescriptionItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class PrescriptionItem(IdMixin, Base):
    __tablename__ = "prescription_items"
    prescription_id: Mapped[str] = mapped_column(ForeignKey("prescriptions.id", ondelete="CASCADE"), nullable=False)
    drug_code: Mapped[str] = mapped_column(String(32), nullable=False)
    drug_name: Mapped[str] = mapped_column(String(120), nullable=False)
    dose_amount: Mapped[float] = mapped_column(Float, nullable=False)
    dose_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    route: Mapped[str] = mapped_column(String(20), default="oral", nullable=False)
    frequency_per_day: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    instructions: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (Index("ix_rx_item_drug", "drug_code"),)
