from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sh_common.db import Base, IdMixin, utcnow


class Drug(Base):
    __tablename__ = "drugs"
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    generic_name: Mapped[str] = mapped_column(String(120), nullable=False)
    drug_class: Mapped[str] = mapped_column(String(80), nullable=False)
    form: Mapped[str] = mapped_column(String(32), nullable=False)
    strength: Mapped[str] = mapped_column(String(32), nullable=False)
    dose_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    max_daily_dose: Mapped[float | None] = mapped_column(Float)  # in dose_unit
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    reorder_level: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    batches: Mapped[list["StockBatch"]] = relationship(lazy="selectin")

    @property
    def on_hand(self) -> int:
        today = date.today()
        return sum(b.quantity for b in self.batches if b.expiry_date >= today)


class DrugInteraction(IdMixin, Base):
    __tablename__ = "drug_interactions"
    drug_a: Mapped[str] = mapped_column(String(120), nullable=False)  # generic name or class, lower case
    drug_b: Mapped[str] = mapped_column(String(120), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # minor, moderate, major
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    source: Mapped[str] = mapped_column(String(160), nullable=False)
    __table_args__ = (Index("uq_interaction_pair", "drug_a", "drug_b", unique=True),)


class StockBatch(IdMixin, Base):
    __tablename__ = "stock_batches"
    drug_code: Mapped[str] = mapped_column(ForeignKey("drugs.code"), nullable=False, index=True)
    batch_no: Mapped[str] = mapped_column(String(40), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class QueuedPrescription(Base):
    __tablename__ = "prescription_queue"
    prescription_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    encounter_id: Mapped[str | None] = mapped_column(String(36))
    prescriber_id: Mapped[str] = mapped_column(String(64), nullable=False)
    items: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending_verification", nullable=False, index=True)
    safety_warnings: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    verified_by: Mapped[str | None] = mapped_column(String(64))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    override_reason: Mapped[str | None] = mapped_column(String(300))
    dispensed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Dispense(IdMixin, Base):
    __tablename__ = "dispenses"
    prescription_id: Mapped[str] = mapped_column(ForeignKey("prescription_queue.prescription_id"), nullable=False,
                                                 index=True)
    drug_code: Mapped[str] = mapped_column(String(32), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    dispensed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    dispensed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
