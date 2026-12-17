from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Sequence, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sh_common.db import Base, IdMixin, TimestampMixin, utcnow

MRN_SEQ = Sequence("patient_mrn_seq", start=100001)


class Patient(IdMixin, TimestampMixin, Base):
    __tablename__ = "patients"
    mrn_number: Mapped[int] = mapped_column(Integer, MRN_SEQ, server_default=MRN_SEQ.next_value(), unique=True)
    first_name: Mapped[str] = mapped_column(String(80), nullable=False)
    last_name: Mapped[str] = mapped_column(String(80), nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    sex: Mapped[str] = mapped_column(String(16), nullable=False)
    phone: Mapped[str] = mapped_column(String(24), nullable=False)
    email: Mapped[str | None] = mapped_column(String(160))
    address: Mapped[str | None] = mapped_column(String(300))
    city: Mapped[str | None] = mapped_column(String(80))
    blood_group: Mapped[str | None] = mapped_column(String(4))
    emergency_contact_name: Mapped[str | None] = mapped_column(String(120))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(24))
    insurance_provider: Mapped[str | None] = mapped_column(String(120))
    insurance_number: Mapped[str | None] = mapped_column(String(60))
    preferred_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    has_portal_account: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    registered_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    consents: Mapped[list["Consent"]] = relationship(back_populates="patient", cascade="all, delete-orphan",
                                                      lazy="selectin")

    __table_args__ = (
        Index("ix_patients_dedup", func.lower(first_name), func.lower(last_name), date_of_birth, phone),
        Index("ix_patients_last_name", func.lower(last_name)),
    )

    @property
    def mrn(self) -> str:
        return f"CC{self.mrn_number}"


class Consent(IdMixin, Base):
    __tablename__ = "consents"
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True)
    consent_type: Mapped[str] = mapped_column(String(40), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    recorded_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    patient: Mapped[Patient] = relationship(back_populates="consents")

    __table_args__ = (Index("uq_consent_type", "patient_id", "consent_type", unique=True),)
