from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

CONSENT_TYPES = ("treatment", "data_processing", "communications", "ai_assistance", "long_term_memory")


class ConsentIn(BaseModel):
    consent_type: str
    granted: bool

    @field_validator("consent_type")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in CONSENT_TYPES:
            raise ValueError(f"consent_type must be one of {CONSENT_TYPES}")
        return v


class ConsentOut(ConsentIn):
    recorded_at: datetime
    model_config = {"from_attributes": True}


class PatientBase(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    date_of_birth: date
    sex: str = Field(pattern=r"^(female|male|other|unknown)$")
    phone: str = Field(pattern=r"^\+?[0-9 ()-]{8,20}$")
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=80)
    blood_group: str | None = Field(default=None, pattern=r"^(A|B|AB|O)[+-]$")
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = Field(default=None, pattern=r"^\+?[0-9 ()-]{8,20}$")
    insurance_provider: str | None = Field(default=None, max_length=120)
    insurance_number: str | None = Field(default=None, max_length=60)
    preferred_language: str = Field(default="en", max_length=16)

    @field_validator("date_of_birth")
    @classmethod
    def _past(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("date_of_birth cannot be in the future")
        return v


class PatientCreate(PatientBase):
    consents: list[ConsentIn] = Field(default_factory=list)


class SelfRegister(PatientCreate):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=10, max_length=200)


class PortalAccount(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=10, max_length=200)


class PatientUpdate(BaseModel):
    """Patients may change contact fields only; reception may also correct demographics."""
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 ()-]{8,20}$")
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=80)
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = Field(default=None, pattern=r"^\+?[0-9 ()-]{8,20}$")
    preferred_language: str | None = Field(default=None, max_length=16)
    insurance_provider: str | None = Field(default=None, max_length=120)
    insurance_number: str | None = Field(default=None, max_length=60)
    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    date_of_birth: date | None = None
    sex: str | None = Field(default=None, pattern=r"^(female|male|other|unknown)$")
    blood_group: str | None = Field(default=None, pattern=r"^(A|B|AB|O)[+-]$")


class PatientFull(PatientBase):
    id: str
    mrn: str
    has_portal_account: bool
    created_at: datetime
    consents: list[ConsentOut] = []
    model_config = {"from_attributes": True}


class PatientMinimal(BaseModel):
    """What lab, pharmacy and billing roles see (R minimal in the access matrix)."""
    id: str
    mrn: str
    first_name: str
    last_name: str
    date_of_birth: date
    sex: str
    insurance_provider: str | None = None
    insurance_number: str | None = None
    model_config = {"from_attributes": True}


class PatientSummary(BaseModel):
    id: str
    mrn: str
    first_name: str
    last_name: str
    date_of_birth: date
    sex: str
    phone_masked: str
    model_config = {"from_attributes": True}


class PatientContact(BaseModel):
    id: str
    first_name: str
    phone: str
    email: str | None = None
    preferred_language: str
    communications_consent: bool
