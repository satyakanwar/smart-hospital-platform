from datetime import datetime, time

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Time
from sqlalchemy.orm import Mapped, mapped_column

from sh_common.db import Base, IdMixin, TimestampMixin


class Department(IdMixin, TimestampMixin, Base):
    __tablename__ = "departments"
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(300))
    location: Mapped[str | None] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class StaffMember(IdMixin, TimestampMixin, Base):
    __tablename__ = "staff"
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # doctor, nurse, ...
    first_name: Mapped[str] = mapped_column(String(80), nullable=False)
    last_name: Mapped[str] = mapped_column(String(80), nullable=False)
    department_id: Mapped[str | None] = mapped_column(ForeignKey("departments.id"), index=True)
    specialty: Mapped[str | None] = mapped_column(String(120))
    qualification: Mapped[str | None] = mapped_column(String(120))
    registration_number: Mapped[str | None] = mapped_column(String(40))
    consultation_fee: Mapped[float | None] = mapped_column(Numeric(10, 2))
    work_email: Mapped[str | None] = mapped_column(String(160))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class WeeklySchedule(IdMixin, Base):
    __tablename__ = "weekly_schedules"
    doctor_id: Mapped[str] = mapped_column(ForeignKey("staff.id", ondelete="CASCADE"), nullable=False, index=True)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)  # 0 = Monday
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    slot_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    __table_args__ = (Index("uq_schedule", "doctor_id", "weekday", "start_time", unique=True),)


class Slot(IdMixin, Base):
    __tablename__ = "slots"
    doctor_id: Mapped[str] = mapped_column(ForeignKey("staff.id", ondelete="CASCADE"), nullable=False)
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.id"), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="free", nullable=False)  # free, booked, blocked
    appointment_id: Mapped[str | None] = mapped_column(String(36))
    block_reason: Mapped[str | None] = mapped_column(String(120))
    __table_args__ = (
        Index("uq_slot_doctor_start", "doctor_id", "start_at", unique=True),
        Index("ix_slot_search", "department_id", "status", "start_at"),
    )
