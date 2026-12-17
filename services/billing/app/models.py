from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, Sequence, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sh_common.db import Base, IdMixin, utcnow

INVOICE_SEQ = Sequence("invoice_number_seq", start=5001)


class Tariff(Base):
    __tablename__ = "tariffs"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    description: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)  # consultation, lab, pharmacy, bed, procedure
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    insurance_covered: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class PatientAccount(Base):
    __tablename__ = "patient_accounts"
    patient_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    mrn: Mapped[str | None] = mapped_column(String(20))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AdmissionStay(Base):
    __tablename__ = "admission_stays"
    admission_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ward_type: Mapped[str] = mapped_column(String(20), nullable=False)
    admitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    discharged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Charge(IdMixin, Base):
    __tablename__ = "charges"
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    encounter_id: Mapped[str | None] = mapped_column(String(36))
    admission_id: Mapped[str | None] = mapped_column(String(36))
    source_ref: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)  # idempotency per event line
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str] = mapped_column(String(160), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    insurance_covered: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)  # open, invoiced, void
    invoice_id: Mapped[str | None] = mapped_column(ForeignKey("invoices.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Invoice(IdMixin, Base):
    __tablename__ = "invoices"
    number: Mapped[int] = mapped_column(Integer, INVOICE_SEQ, server_default=INVOICE_SEQ.next_value(), unique=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(8), nullable=False)  # opd, ipd
    encounter_id: Mapped[str | None] = mapped_column(String(36))
    admission_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(20), default="issued", nullable=False)
    subtotal: Mapped[float] = mapped_column(Float, nullable=False)
    tax: Mapped[float] = mapped_column(Float, default=0, nullable=False)
    discount: Mapped[float] = mapped_column(Float, default=0, nullable=False)
    total: Mapped[float] = mapped_column(Float, nullable=False)
    amount_paid: Mapped[float] = mapped_column(Float, default=0, nullable=False)
    pdf_path: Mapped[str | None] = mapped_column(String(300))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    lines: Mapped[list[Charge]] = relationship(lazy="selectin", order_by="Charge.created_at")
    payments: Mapped[list["Payment"]] = relationship(lazy="selectin")

    @property
    def invoice_number(self) -> str:
        return f"INV-{self.number}"

    @property
    def balance(self) -> float:
        return round(self.total - self.amount_paid, 2)


class Payment(IdMixin, Base):
    __tablename__ = "payments"
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(80))
    received_by: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Claim(IdMixin, Base):
    __tablename__ = "claims"
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(String(36), nullable=False)
    insurer: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="prechecked", nullable=False)
    documents: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    findings: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    ready: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    claimed_amount: Mapped[float] = mapped_column(Float, default=0, nullable=False)
    insurer_reference: Mapped[str | None] = mapped_column(String(60))
    insurer_decision: Mapped[str | None] = mapped_column(String(200))
    prechecked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by: Mapped[str | None] = mapped_column(String(64))
