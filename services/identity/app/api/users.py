"""User and role management (administrators), and patient portal accounts (patient service)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from sh_common.app import SessionDep
from sh_common.audit import audit
from sh_common.auth import Principal, Role, require_roles
from sh_common.errors import Conflict, NotFound, ValidationFailed
from sh_common.schemas import Page, PageDep

from .. import security
from ..models import RefreshToken, User
from ..schemas import ROLES, PatientAccountCreate, UserCreate, UserOut, UserUpdate

router = APIRouter(prefix="/v1", tags=["users"])
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN))]

# Case study section 6.2. Enforced inside each service; published here for the admin portal.
PERMISSIONS = {
    "patient": {"patient": "R/W (own)", "appointments": "R/W (own)", "emr": "R summary (own)",
                "lab": "R released (own)", "pharmacy": "-", "billing": "R (own)", "beds": "-", "telemetry": "-"},
    "receptionist": {"patient": "R/W", "appointments": "R/W", "emr": "-", "lab": "-", "pharmacy": "-",
                     "billing": "-", "beds": "R", "telemetry": "-"},
    "doctor": {"patient": "R", "appointments": "R", "emr": "R/W/A", "lab": "R, order", "pharmacy": "R, prescribe",
               "billing": "-", "beds": "R", "telemetry": "-"},
    "nurse": {"patient": "R", "appointments": "R", "emr": "R/W (vitals)", "lab": "R", "pharmacy": "R",
              "billing": "-", "beds": "R/W", "telemetry": "-"},
    "lab_technician": {"patient": "R minimal", "appointments": "-", "emr": "-", "lab": "R/W", "pharmacy": "-",
                       "billing": "-", "beds": "-", "telemetry": "-"},
    "pharmacist": {"patient": "R minimal", "appointments": "-", "emr": "R prescriptions", "lab": "-",
                   "pharmacy": "R/W/A", "billing": "-", "beds": "-", "telemetry": "-"},
    "billing_officer": {"patient": "R minimal", "appointments": "R", "emr": "-", "lab": "-", "pharmacy": "-",
                        "billing": "R/W/A", "beds": "-", "telemetry": "-"},
    "admin": {"patient": "R", "appointments": "R", "emr": "-", "lab": "-", "pharmacy": "R", "billing": "R",
              "beds": "R/W", "telemetry": "R aggregates"},
    "sre": {"patient": "-", "appointments": "-", "emr": "-", "lab": "-", "pharmacy": "-", "billing": "-",
            "beds": "-", "telemetry": "R (no patient content)"},
}


@router.get("/roles")
async def roles(_: Admin) -> dict:
    return {"roles": ROLES, "permissions": PERMISSIONS}


@router.get("/users", response_model=Page[UserOut])
async def list_users(_: Admin, session: SessionDep, page: PageDep,
                     role: str | None = Query(default=None)) -> Page[UserOut]:
    q = select(User)
    if role:
        q = q.where(User.role == role)
    total = (await session.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await session.execute(q.order_by(User.username).limit(page.limit).offset(page.offset))).scalars().all()
    return Page(items=[UserOut.model_validate(u) for u in rows], total=total, limit=page.limit, offset=page.offset)


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(body: UserCreate, admin: Admin, session: SessionDep) -> UserOut:
    if body.role not in ROLES or body.role == Role.PATIENT:
        raise ValidationFailed("Staff role required; patient accounts are created by the patient service")
    user = User(username=body.username.lower(), password_hash=security.hash_password(body.password),
                role=body.role, display_name=body.display_name, staff_id=body.staff_id)
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise Conflict("Username already exists") from exc
    audit(session, admin, "create", "user", user.id, purpose="user_admin")
    await session.commit()
    return UserOut.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(user_id: str, body: UserUpdate, admin: Admin, session: SessionDep) -> UserOut:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    if body.role is not None:
        if body.role not in ROLES:
            raise ValidationFailed("Unknown role")
        user.role = body.role
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.staff_id is not None:
        user.staff_id = body.staff_id
    if body.active is not None:
        user.active = body.active
        if not body.active:  # disabling an account revokes its sessions
            for rt in (await session.execute(select(RefreshToken).where(RefreshToken.user_id == user.id))).scalars():
                rt.revoked = True
    audit(session, admin, "update", "user", user.id, purpose="user_admin")
    await session.commit()
    return UserOut.model_validate(user)


@router.post("/users/patient-account", response_model=UserOut, status_code=201)
async def create_patient_account(
        body: PatientAccountCreate, session: SessionDep,
        caller: Annotated[Principal, Depends(require_roles(Role.SERVICE))]) -> UserOut:
    """Called by the patient service during self-registration or when reception opens a portal account."""
    user = User(username=body.username.lower(), password_hash=security.hash_password(body.password),
                role=Role.PATIENT, display_name=body.display_name, patient_id=body.patient_id)
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise Conflict("Username already exists") from exc
    audit(session, caller, "create", "user", user.id, patient_id=body.patient_id, purpose="patient_account")
    await session.commit()
    return UserOut.model_validate(user)
