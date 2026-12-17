from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sh_common.db import Base, IdMixin, utcnow


class TestDefinition(Base):
    __test__ = False  # not a pytest test class
    __tablename__ = "test_catalog"
    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    test_group: Mapped[str] = mapped_column(String(40), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    ref_low: Mapped[float | None] = mapped_column(Float)
    ref_high: Mapped[float | None] = mapped_column(Float)
    critical_low: Mapped[float | None] = mapped_column(Float)
    critical_high: Mapped[float | None] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float, default=0, nullable=False)
    turnaround_minutes: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    specimen: Mapped[str] = mapped_column(String(40), default="blood", nullable=False)


class LabOrder(Base):
    __tablename__ = "lab_orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # same id as the EMR order
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    encounter_id: Mapped[str | None] = mapped_column(String(36))
    ordering_doctor_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    tests: Mapped[list] = mapped_column(JSON, nullable=False)
    priority: Mapped[str] = mapped_column(String(10), default="routine", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ordered", nullable=False, index=True)
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resulted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_to_patient: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(64))
    results: Mapped[list["LabResult"]] = relationship(lazy="selectin", order_by="LabResult.test_code")


class LabResult(IdMixin, Base):
    __tablename__ = "lab_results"
    order_id: Mapped[str] = mapped_column(ForeignKey("lab_orders.id"), nullable=False, index=True)
    test_code: Mapped[str] = mapped_column(String(16), nullable=False)
    test_name: Mapped[str] = mapped_column(String(120), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    ref_low: Mapped[float | None] = mapped_column(Float)
    ref_high: Mapped[float | None] = mapped_column(Float)
    flag: Mapped[str] = mapped_column(String(16), nullable=False)  # normal, low, high, critical_low, critical_high
    critical: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    entered_by: Mapped[str] = mapped_column(String(64), nullable=False)
    entered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CriticalAlert(IdMixin, Base):
    __tablename__ = "critical_alerts"
    result_id: Mapped[str] = mapped_column(ForeignKey("lab_results.id"), nullable=False, unique=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False)
    doctor_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    test_code: Mapped[str] = mapped_column(String(16), nullable=False)
    flag: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="sent", nullable=False, index=True)  # sent, acknowledged, late
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[str | None] = mapped_column(String(64))
    late: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
