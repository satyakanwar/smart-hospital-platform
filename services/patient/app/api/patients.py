"""Patient registration, demographics, consent and search (PAT-1, PAT-2)."""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select

from sh_common.app import SessionDep
from sh_common.audit import audit, enforce_patient_scope
from sh_common.auth import Principal, Role, ensure_patient_scope, require_roles
from sh_common.errors import AppError, Conflict, Forbidden, NotFound
from sh_common.http_client import ServiceClient
from sh_common.messaging import publish_event
from sh_common.privacy import mask_phone
from sh_common.schemas import Page, PageDep

from ..config import settings
from ..models import Consent, Patient
from ..schemas import (ConsentIn, ConsentOut, PatientContact, PatientCreate, PatientFull, PatientMinimal,
                       PatientSummary, PatientUpdate, PortalAccount, SelfRegister)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/patients", tags=["patients"])

FULL_VIEW = (Role.PATIENT, Role.RECEPTIONIST, Role.DOCTOR, Role.NURSE, Role.ADMIN)
MINIMAL_VIEW = (Role.LAB_TECH, Role.PHARMACIST, Role.BILLING)
SEARCHERS = (Role.RECEPTIONIST, Role.DOCTOR, Role.NURSE, Role.ADMIN, Role.LAB_TECH, Role.PHARMACIST, Role.BILLING)
CONTACT_FIELDS = {"phone", "email", "address", "city", "emergency_contact_name", "emergency_contact_phone",
                  "preferred_language"}

Registrar = Annotated[Principal, Depends(require_roles(Role.RECEPTIONIST, Role.ADMIN))]
Reader = Annotated[Principal, Depends(require_roles(*FULL_VIEW, *MINIMAL_VIEW))]
Searcher = Annotated[Principal, Depends(require_roles(*SEARCHERS))]


async def _find_duplicate(session, body) -> Patient | None:
    return (await session.execute(select(Patient).where(
        func.lower(Patient.first_name) == body.first_name.strip().lower(),
        func.lower(Patient.last_name) == body.last_name.strip().lower(),
        Patient.date_of_birth == body.date_of_birth,
        Patient.phone == body.phone))).scalars().first()


async def _create(session, body: PatientCreate, role: str) -> Patient:
    if dup := await _find_duplicate(session, body):
        raise AppError("A patient with the same name, date of birth and phone already exists",
                       code="DUPLICATE_PATIENT", status=409, details={"existing_patient_id": dup.id})
    data = body.model_dump(exclude={"consents", "username", "password"})
    data["first_name"], data["last_name"] = data["first_name"].strip(), data["last_name"].strip()
    patient = Patient(**data, registered_by_role=role)
    session.add(patient)
    await session.flush()
    for c in body.consents:
        session.add(Consent(patient_id=patient.id, consent_type=c.consent_type, granted=c.granted,
                            recorded_by_role=role))
    await session.flush()
    return patient


def _registered_event(session, patient: Patient, channel: str) -> None:
    # Identifiers only: no name, phone or date of birth in the event.
    publish_event(session, "PatientRegistered", {"patient_id": patient.id, "mrn": patient.mrn, "channel": channel},
                  patient_id=patient.id)


async def _load(session, patient_id: str) -> Patient:
    patient = await session.get(Patient, patient_id)
    if patient is None:
        raise NotFound("Patient not found")
    await session.refresh(patient, ["consents"])
    return patient


@router.post("", response_model=PatientFull, status_code=201)
async def register(body: PatientCreate, user: Registrar, session: SessionDep, request: Request) -> PatientFull:
    patient = await _create(session, body, user.role)
    _registered_event(session, patient, "reception")
    audit(session, user, "create", "patient", patient.id, patient_id=patient.id, purpose="registration",
          source_ip=request.client.host if request.client else None)
    await session.commit()
    return PatientFull.model_validate(await _load(session, patient.id))


@router.post("/self-register", response_model=PatientFull, status_code=201)
async def self_register(body: SelfRegister, session: SessionDep) -> PatientFull:
    """Public: the patient portal sign-up. Creates the record and the portal account together."""
    patient = await _create(session, body, Role.PATIENT)
    identity = ServiceClient("identity-service", settings.identity_url)
    # If the account cannot be created the transaction is rolled back, so no orphan patient record remains.
    await identity.post("/v1/users/patient-account", as_service=True, json={
        "username": body.username, "password": body.password,
        "display_name": f"{patient.first_name} {patient.last_name}", "patient_id": patient.id})
    patient.has_portal_account = True
    _registered_event(session, patient, "portal")
    audit(session, Principal(sub=f"patient:{patient.id}", role=Role.PATIENT, patient_id=patient.id), "create",
          "patient", patient.id, patient_id=patient.id, purpose="self_registration")
    await session.commit()
    return PatientFull.model_validate(await _load(session, patient.id))


@router.post("/{patient_id}/portal-account", status_code=201)
async def open_portal_account(patient_id: str, body: PortalAccount, user: Registrar, session: SessionDep) -> dict:
    patient = await _load(session, patient_id)
    if patient.has_portal_account:
        raise Conflict("Patient already has a portal account")
    identity = ServiceClient("identity-service", settings.identity_url)
    await identity.post("/v1/users/patient-account", as_service=True, json={
        "username": body.username, "password": body.password,
        "display_name": f"{patient.first_name} {patient.last_name}", "patient_id": patient.id})
    patient.has_portal_account = True
    audit(session, user, "create", "portal_account", patient.id, patient_id=patient.id, purpose="portal_account")
    await session.commit()
    return {"patient_id": patient.id, "portal_account": True}


@router.get("", response_model=Page[PatientSummary])
async def search(user: Searcher, session: SessionDep, page: PageDep,
                 q: str | None = Query(default=None, max_length=80, description="Name, MRN or phone"),
                 ) -> Page[PatientSummary]:
    stmt = select(Patient)
    if q:
        term = q.strip()
        conds = [func.lower(Patient.first_name).like(f"{term.lower()}%"),
                 func.lower(Patient.last_name).like(f"{term.lower()}%"),
                 Patient.phone.like(f"%{term}%")]
        if term.upper().startswith("CC") and term[2:].isdigit():
            conds.append(Patient.mrn_number == int(term[2:]))
        stmt = stmt.where(or_(*conds))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(Patient.last_name, Patient.first_name)
                                  .limit(page.limit).offset(page.offset))).scalars().all()
    audit(session, user, "search", "patient", None, purpose="patient_search")
    await session.commit()
    items = [PatientSummary(id=p.id, mrn=p.mrn, first_name=p.first_name, last_name=p.last_name,
                            date_of_birth=p.date_of_birth, sex=p.sex, phone_masked=mask_phone(p.phone) or "")
             for p in rows]
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/{patient_id}", response_model=PatientFull | PatientMinimal)
async def read(patient_id: str, user: Reader, session: SessionDep, request: Request,
               purpose: str = Query(default="care", max_length=40)):
    await enforce_patient_scope(session, user, patient_id, "patient")
    patient = await _load(session, patient_id)
    audit(session, user, "read", "patient", patient.id, patient_id=patient.id, purpose=purpose,
          source_ip=request.client.host if request.client else None)
    await session.commit()
    if user.role in MINIMAL_VIEW:
        return PatientMinimal.model_validate(patient)
    return PatientFull.model_validate(patient)


@router.put("/{patient_id}", response_model=PatientFull)
async def update(patient_id: str, body: PatientUpdate, session: SessionDep, request: Request,
                 user: Annotated[Principal, Depends(require_roles(Role.PATIENT, Role.RECEPTIONIST, Role.ADMIN))],
                 ) -> PatientFull:
    ensure_patient_scope(user, patient_id)
    patient = await _load(session, patient_id)
    changes = body.model_dump(exclude_unset=True)
    if user.role == Role.PATIENT and set(changes) - CONTACT_FIELDS:
        raise Forbidden("Patients may only update contact details")
    for field, value in changes.items():
        setattr(patient, field, value)
    publish_event(session, "PatientUpdated", {"patient_id": patient.id, "fields": sorted(changes)},
                  patient_id=patient.id)
    audit(session, user, "update", "patient", patient.id, patient_id=patient.id, purpose="demographics",
          source_ip=request.client.host if request.client else None)
    await session.commit()
    return PatientFull.model_validate(await _load(session, patient.id))


@router.get("/{patient_id}/consents", response_model=list[ConsentOut])
async def consents(patient_id: str, session: SessionDep,
                   user: Annotated[Principal, Depends(require_roles(Role.PATIENT, Role.RECEPTIONIST, Role.DOCTOR,
                                                                    Role.NURSE, Role.ADMIN, Role.SERVICE))]):
    ensure_patient_scope(user, patient_id)
    patient = await _load(session, patient_id)
    return [ConsentOut.model_validate(c) for c in patient.consents]


@router.put("/{patient_id}/consents", response_model=list[ConsentOut])
async def set_consents(patient_id: str, body: list[ConsentIn], session: SessionDep,
                       user: Annotated[Principal, Depends(require_roles(Role.PATIENT, Role.RECEPTIONIST))]):
    ensure_patient_scope(user, patient_id)
    patient = await _load(session, patient_id)
    existing = {c.consent_type: c for c in patient.consents}
    for c in body:
        if c.consent_type in existing:
            existing[c.consent_type].granted = c.granted
            existing[c.consent_type].recorded_by_role = user.role
        else:
            session.add(Consent(patient_id=patient.id, consent_type=c.consent_type, granted=c.granted,
                                recorded_by_role=user.role))
    audit(session, user, "update", "consent", patient.id, patient_id=patient.id, purpose="consent")
    await session.commit()
    return [ConsentOut.model_validate(c) for c in (await _load(session, patient.id)).consents]


@router.get("/{patient_id}/contact", response_model=PatientContact)
async def contact(patient_id: str, session: SessionDep,
                  caller: Annotated[Principal, Depends(require_roles(Role.SERVICE))],
                  purpose: str = Query(default="notification", max_length=40)) -> PatientContact:
    """Service-only: the Notification service resolves where to send a message. Audited."""
    patient = await _load(session, patient_id)
    comms = next((c.granted for c in patient.consents if c.consent_type == "communications"), False)
    audit(session, caller, "read", "patient_contact", patient.id, patient_id=patient.id, purpose=purpose)
    await session.commit()
    return PatientContact(id=patient.id, first_name=patient.first_name, phone=patient.phone, email=patient.email,
                          preferred_language=patient.preferred_language, communications_consent=comms)
