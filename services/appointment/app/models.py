from datetime import date, datetime

from sqlalchemy import Date, DateTime, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from sh_common.db import Base, IdMixin, TimestampMixin

ACTIVE_STATUSES = ("booked", "checked_in", "in_consultation", "completed")


class Appointment(IdMixin, TimestampMixin, Base):
    __tablename__ = "appointments"
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    doctor_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    doctor_name: Mapped[str] = mapped_column(String(120), nullable=False)
    department_id: Mapped[str] = mapped_column(String(36), nullable=False)
    department_code: Mapped[str] = mapped_column(String(20), nullable=False)
    slot_id: Mapped[str] = mapped_column(String(36), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="booked", nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)  # portal, reception, agent
    visit_type: Mapped[str] = mapped_column(String(16), default="scheduled", nullable=False)  # scheduled, walk_in
    reason: Mapped[str | None] = mapped_column(String(200))
    booked_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consultation_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_reason: Mapped[str | None] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    __mapper_args__ = {"version_id_col": version}
    __table_args__ = (
        # The double-booking guard: at most one live appointment per slot, enforced by PostgreSQL.
        Index("uq_appointment_active_slot", "slot_id", unique=True,
              postgresql_where=text("status IN ('booked','checked_in','in_consultation','completed')")),
        Index("ix_appointment_doctor_day", "doctor_id", "start_at"),
    )


class WaitlistEntry(IdMixin, TimestampMixin, Base):
    __tablename__ = "waitlist"
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    department_code: Mapped[str] = mapped_column(String(20), nullable=False)
    doctor_id: Mapped[str | None] = mapped_column(String(36))
    preferred_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="waiting", nullable=False)  # waiting, offered, booked, expired
    offered_slot_id: Mapped[str | None] = mapped_column(String(36))
    offered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
