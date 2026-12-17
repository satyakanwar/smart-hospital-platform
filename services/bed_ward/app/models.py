from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sh_common.db import Base, IdMixin, utcnow


class Ward(IdMixin, Base):
    __tablename__ = "wards"
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    ward_type: Mapped[str] = mapped_column(String(20), nullable=False)  # general, icu, private, pediatric, maternity
    floor: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    beds: Mapped[list["Bed"]] = relationship(lazy="selectin", order_by="Bed.label")


class Bed(IdMixin, Base):
    __tablename__ = "beds"
    ward_id: Mapped[str] = mapped_column(ForeignKey("wards.id"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="available", nullable=False)  # available, occupied, cleaning, maintenance
    __table_args__ = (Index("uq_bed_label", "ward_id", "label", unique=True),)


class Admission(IdMixin, Base):
    __tablename__ = "admissions"
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    bed_id: Mapped[str] = mapped_column(ForeignKey("beds.id"), nullable=False)
    ward_id: Mapped[str] = mapped_column(ForeignKey("wards.id"), nullable=False)
    attending_doctor_id: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="admitted", nullable=False)  # admitted, discharged, cancelled
    admitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expected_discharge: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discharged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        # One patient per bed and one bed per patient, enforced by PostgreSQL.
        Index("uq_active_admission_bed", "bed_id", unique=True, postgresql_where=text("status = 'admitted'")),
        Index("uq_active_admission_patient", "patient_id", unique=True, postgresql_where=text("status = 'admitted'")),
    )


class Transfer(IdMixin, Base):
    __tablename__ = "transfers"
    admission_id: Mapped[str] = mapped_column(ForeignKey("admissions.id"), nullable=False, index=True)
    from_bed_id: Mapped[str] = mapped_column(String(36), nullable=False)
    to_bed_id: Mapped[str] = mapped_column(String(36), nullable=False)
    transferred_by: Mapped[str] = mapped_column(String(64), nullable=False)
    transferred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
