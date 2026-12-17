from datetime import datetime

from pydantic import BaseModel, Field

from sh_common.auth import Role

ROLES = [Role.PATIENT, Role.RECEPTIONIST, Role.DOCTOR, Role.NURSE, Role.LAB_TECH, Role.PHARMACIST, Role.BILLING,
         Role.ADMIN, Role.SRE]


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    username: str
    role: str
    display_name: str
    patient_id: str | None = None
    staff_id: str | None = None
    active: bool
    last_login_at: datetime | None = None

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int
    user: UserOut | None = None


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


class ServiceTokenRequest(BaseModel):
    client_id: str = Field(max_length=80)
    client_secret: str = Field(max_length=200)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=10, max_length=200)
    role: str
    display_name: str = Field(min_length=1, max_length=120)
    staff_id: str | None = None
    patient_id: str | None = None


class PatientAccountCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=10, max_length=200)
    display_name: str = Field(min_length=1, max_length=120)
    patient_id: str


class UserUpdate(BaseModel):
    active: bool | None = None
    role: str | None = None
    display_name: str | None = Field(default=None, max_length=120)
    staff_id: str | None = None
