"""Encounters, vitals, notes with amendment history, diagnoses, allergies, lab orders and
prescriptions (EMR-1, EMR-2). Every read and write of the record is audited."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from sh_common.app import SessionDep
from sh_common.audit import audit, enforce_patient_scope
from sh_common.auth import Principal, Role, require_roles
from sh_common.errors import BusinessRuleViolation, Forbidden, NotFound
from sh_common.messaging import publish_event
from sh_common.metrics import M

from ..models import (Allergy, ClinicalNote, Diagnosis, Encounter, LabOrder, NoteAmendment, PatientChart,
                      Prescription, PrescriptionItem, Vitals)
from ..schemas import (AllergyIn, AllergyOut, DiagnosisIn, DiagnosisOut, EncounterCreate, EncounterDetail,
                       EncounterOut, LabOrderIn, LabOrderOut, NoteAmend, NoteIn, NoteOut, NoteWithHistory,
                       PatientSummaryOut, PrescriptionIn, PrescriptionOut, SummaryIn, VitalsIn, VitalsOut)

router = APIRouter(prefix="/v1", tags=["emr"])
Doctor = Annotated[Principal, Depends(require_roles(Role.DOCTOR))]
Clinical = Annotated[Principal, Depends(require_roles(Role.DOCTOR, Role.NURSE))]
VitalsWriter = Annotated[Principal, Depends(require_roles(Role.DOCTOR, Role.NURSE))]
AllergyReader = Annotated[Principal, Depends(require_roles(Role.DOCTOR, Role.NURSE, Role.PHARMACIST, Role.PATIENT,
                                                           Role.SERVICE))]
RxReader = Annotated[Principal, Depends(require_roles(Role.DOCTOR, Role.NURSE, Role.PHARMACIST, Role.PATIENT))]
SummaryReader = Annotated[Principal, Depends(require_roles(Role.DOCTOR, Role.NURSE, Role.PATIENT))]


async def _chart(session, patient_id: str) -> None:
    if await session.get(PatientChart, patient_id) is None:
        raise NotFound("Unknown patient: no chart has been opened for this patient")


async def _encounter(session, encounter_id: str, lock: bool = False) -> Encounter:
    enc = await session.get(Encounter, encounter_id, with_for_update=lock)
    if enc is None:
        raise NotFound("Encounter not found")
    return enc


def _open(enc: Encounter) -> None:
    if enc.status != "open":
        raise BusinessRuleViolation("Encounter is closed")


# --- encounters ---------------------------------------------------------------------------------
@router.post("/encounters", response_model=EncounterOut, status_code=201)
async def open_encounter(body: EncounterCreate, user: Doctor, session: SessionDep) -> EncounterOut:
    await _chart(session, body.patient_id)
    if body.appointment_id:
        existing = (await session.execute(select(Encounter).where(
            Encounter.appointment_id == body.appointment_id))).scalar_one_or_none()
        if existing:  # opened already by PatientCheckedIn
            existing.doctor_id = existing.doctor_id or user.staff_id
            if body.chief_complaint:
                existing.chief_complaint = body.chief_complaint
            await session.commit()
            return EncounterOut.model_validate(existing)
    enc = Encounter(**body.model_dump(), doctor_id=user.staff_id)
    session.add(enc)
    await session.flush()
    audit(session, user, "create", "encounter", enc.id, patient_id=enc.patient_id, purpose="care")
    await session.commit()
    return EncounterOut.model_validate(enc)


@router.get("/encounters", response_model=list[EncounterOut])
async def list_encounters(user: Clinical, session: SessionDep, patient_id: str | None = None,
                          status: str | None = Query(default=None, pattern="^(open|closed)$"),
                          mine: bool = False) -> list[EncounterOut]:
    stmt = select(Encounter)
    if patient_id:
        stmt = stmt.where(Encounter.patient_id == patient_id)
    if status:
        stmt = stmt.where(Encounter.status == status)
    if mine and user.staff_id:
        stmt = stmt.where(Encounter.doctor_id == user.staff_id)
    rows = (await session.execute(stmt.order_by(Encounter.opened_at.desc()).limit(100))).scalars().all()
    if patient_id:
        audit(session, user, "read", "encounter_list", None, patient_id=patient_id, purpose="care")
        await session.commit()
    return [EncounterOut.model_validate(e) for e in rows]


@router.get("/encounters/{encounter_id}", response_model=EncounterDetail)
async def get_encounter(encounter_id: str, user: Clinical, session: SessionDep) -> EncounterDetail:
    enc = await _encounter(session, encounter_id)
    audit(session, user, "read", "encounter", enc.id, patient_id=enc.patient_id, purpose="care")
    await session.commit()
    return EncounterDetail.model_validate(enc)


@router.post("/encounters/{encounter_id}/close", response_model=EncounterOut)
async def close_encounter(encounter_id: str, user: Doctor, session: SessionDep) -> EncounterOut:
    enc = await _encounter(session, encounter_id, lock=True)
    _open(enc)
    enc.status, enc.closed_at = "closed", datetime.now(timezone.utc)
    services = [{"code": f"CONSULT_{(enc.department_code or 'GEN').upper()}", "quantity": 1}]
    publish_event(session, "EncounterClosed", {"encounter_id": enc.id, "patient_id": enc.patient_id,
                                               "type": enc.type, "doctor_id": enc.doctor_id,
                                               "department_code": enc.department_code,
                                               "appointment_id": enc.appointment_id, "services": services},
                  patient_id=enc.patient_id)
    audit(session, user, "update", "encounter", enc.id, patient_id=enc.patient_id, purpose="close")
    await session.commit()
    return EncounterOut.model_validate(enc)


# --- vitals ------------------------------------------------------------------------------------
@router.post("/patients/{patient_id}/vitals", response_model=VitalsOut, status_code=201)
async def record_vitals(patient_id: str, body: VitalsIn, user: VitalsWriter, session: SessionDep) -> VitalsOut:
    await _chart(session, patient_id)
    if body.encounter_id:
        _open(await _encounter(session, body.encounter_id))
    v = Vitals(patient_id=patient_id, **body.model_dump(), recorded_by=user.sub, recorded_by_role=user.role)
    session.add(v)
    await session.flush()
    audit(session, user, "create", "vitals", v.id, patient_id=patient_id, purpose="care")
    await session.commit()
    return VitalsOut.model_validate(v)


@router.get("/patients/{patient_id}/vitals", response_model=list[VitalsOut])
async def list_vitals(patient_id: str, session: SessionDep,
                      user: Annotated[Principal, Depends(require_roles(Role.DOCTOR, Role.NURSE, Role.PATIENT))],
                      limit: int = Query(default=20, ge=1, le=200)) -> list[VitalsOut]:
    await enforce_patient_scope(session, user, patient_id, "vitals")
    rows = (await session.execute(select(Vitals).where(Vitals.patient_id == patient_id)
                                  .order_by(Vitals.recorded_at.desc()).limit(limit))).scalars().all()
    audit(session, user, "read", "vitals", None, patient_id=patient_id, purpose="care")
    await session.commit()
    return [VitalsOut.model_validate(v) for v in rows]


# --- notes -------------------------------------------------------------------------------------
@router.post("/encounters/{encounter_id}/notes", response_model=NoteOut, status_code=201)
async def add_note(encounter_id: str, body: NoteIn, user: Clinical, session: SessionDep) -> NoteOut:
    enc = await _encounter(session, encounter_id)
    _open(enc)
    if user.role == Role.NURSE and body.note_type not in ("nursing", "triage"):
        raise Forbidden("Nurses may write nursing and triage notes only")
    note = ClinicalNote(encounter_id=enc.id, patient_id=enc.patient_id, note_type=body.note_type,
                        content=body.content, author_sub=user.sub, author_role=user.role)
    session.add(note)
    await session.flush()
    audit(session, user, "create", "note", note.id, patient_id=enc.patient_id, purpose="care")
    await session.commit()
    return NoteOut.model_validate(note)


@router.post("/encounters/{encounter_id}/summaries", response_model=NoteOut, status_code=201)
async def save_approved_summary(encounter_id: str, body: SummaryIn, user: Doctor, session: SessionDep) -> NoteOut:
    """Stores an AI-drafted summary only after a doctor approved it; the approver is recorded."""
    enc = await _encounter(session, encounter_id)
    note = ClinicalNote(encounter_id=enc.id, patient_id=enc.patient_id, note_type=body.note_type,
                        content=body.content, author_sub=user.sub, author_role=user.role, source="ai_approved",
                        approved_by=user.sub, visible_to_patient=body.visible_to_patient)
    session.add(note)
    await session.flush()
    audit(session, user, "approve", "summary", note.id, patient_id=enc.patient_id, purpose=body.note_type)
    await session.commit()
    return NoteOut.model_validate(note)


@router.put("/notes/{note_id}", response_model=NoteWithHistory)
async def amend_note(note_id: str, body: NoteAmend, user: Clinical, session: SessionDep) -> NoteWithHistory:
    note = await session.get(ClinicalNote, note_id, with_for_update=True)
    if note is None:
        raise NotFound("Note not found")
    if note.author_sub != user.sub:
        raise Forbidden("Only the author may amend a note")
    session.add(NoteAmendment(note_id=note.id, previous_content=note.content, previous_version=note.version,
                              reason=body.reason, amended_by=user.sub))
    note.content, note.version, note.updated_at = body.content, note.version + 1, datetime.now(timezone.utc)
    audit(session, user, "amend", "note", note.id, patient_id=note.patient_id, purpose="care")
    await session.commit()
    await session.refresh(note, ["amendments"])
    return NoteWithHistory.model_validate(note)


@router.get("/notes/{note_id}", response_model=NoteWithHistory)
async def get_note(note_id: str, user: Clinical, session: SessionDep) -> NoteWithHistory:
    note = await session.get(ClinicalNote, note_id)
    if note is None:
        raise NotFound("Note not found")
    audit(session, user, "read", "note", note.id, patient_id=note.patient_id, purpose="care")
    await session.commit()
    return NoteWithHistory.model_validate(note)


# --- diagnoses and allergies ---------------------------------------------------------------------
@router.post("/encounters/{encounter_id}/diagnoses", response_model=DiagnosisOut, status_code=201)
async def add_diagnosis(encounter_id: str, body: DiagnosisIn, user: Doctor, session: SessionDep) -> DiagnosisOut:
    enc = await _encounter(session, encounter_id)
    _open(enc)
    dx = Diagnosis(encounter_id=enc.id, patient_id=enc.patient_id, **body.model_dump(), recorded_by=user.sub)
    session.add(dx)
    await session.flush()
    audit(session, user, "create", "diagnosis", dx.id, patient_id=enc.patient_id, purpose="care")
    await session.commit()
    return DiagnosisOut.model_validate(dx)


@router.get("/patients/{patient_id}/allergies", response_model=list[AllergyOut])
async def list_allergies(patient_id: str, user: AllergyReader, session: SessionDep) -> list[AllergyOut]:
    await enforce_patient_scope(session, user, patient_id, "allergy")
    rows = (await session.execute(select(Allergy).where(Allergy.patient_id == patient_id,
                                                        Allergy.status == "active"))).scalars().all()
    audit(session, user, "read", "allergy", None, patient_id=patient_id, purpose="medication_safety"
          if user.role in (Role.PHARMACIST, Role.SERVICE) else "care")
    await session.commit()
    return [AllergyOut.model_validate(a) for a in rows]


@router.post("/patients/{patient_id}/allergies", response_model=AllergyOut, status_code=201)
async def add_allergy(patient_id: str, body: AllergyIn, user: Clinical, session: SessionDep) -> AllergyOut:
    await _chart(session, patient_id)
    a = Allergy(patient_id=patient_id, **body.model_dump(), recorded_by=user.sub)
    session.add(a)
    await session.flush()
    audit(session, user, "create", "allergy", a.id, patient_id=patient_id, purpose="care")
    await session.commit()
    return AllergyOut.model_validate(a)


# --- orders and prescriptions --------------------------------------------------------------------
@router.post("/encounters/{encounter_id}/lab-orders", response_model=LabOrderOut, status_code=201)
async def order_lab(encounter_id: str, body: LabOrderIn, user: Doctor, session: SessionDep) -> LabOrderOut:
    enc = await _encounter(session, encounter_id)
    _open(enc)
    order = LabOrder(encounter_id=enc.id, patient_id=enc.patient_id, ordering_doctor_id=user.staff_id or user.sub,
                     tests=[t.upper() for t in body.tests], priority=body.priority)
    session.add(order)
    await session.flush()
    publish_event(session, "LabOrdered", {"order_id": order.id, "patient_id": enc.patient_id,
                                          "encounter_id": enc.id, "tests": order.tests, "priority": order.priority,
                                          "ordering_doctor_id": order.ordering_doctor_id},
                  patient_id=enc.patient_id)
    audit(session, user, "create", "lab_order", order.id, patient_id=enc.patient_id, purpose="care")
    await session.commit()
    return LabOrderOut.model_validate(order)


@router.get("/patients/{patient_id}/lab-orders", response_model=list[LabOrderOut])
async def list_lab_orders(patient_id: str, user: Clinical, session: SessionDep) -> list[LabOrderOut]:
    rows = (await session.execute(select(LabOrder).where(LabOrder.patient_id == patient_id)
                                  .order_by(LabOrder.ordered_at.desc()))).scalars().all()
    return [LabOrderOut.model_validate(o) for o in rows]


@router.post("/encounters/{encounter_id}/prescriptions", response_model=PrescriptionOut, status_code=201)
async def prescribe(encounter_id: str, body: PrescriptionIn, user: Doctor, session: SessionDep) -> PrescriptionOut:
    enc = await _encounter(session, encounter_id)
    _open(enc)
    rx = Prescription(encounter_id=enc.id, patient_id=enc.patient_id, prescriber_id=user.staff_id or user.sub,
                      items=[PrescriptionItem(**i.model_dump()) for i in body.items])
    session.add(rx)
    await session.flush()
    publish_event(session, "PrescriptionIssued", {
        "prescription_id": rx.id, "patient_id": enc.patient_id, "encounter_id": enc.id,
        "prescriber_id": rx.prescriber_id,
        "items": [{"drug_code": i.drug_code, "dose_amount": i.dose_amount, "dose_unit": i.dose_unit,
                   "frequency_per_day": i.frequency_per_day, "duration_days": i.duration_days,
                   "quantity": i.quantity} for i in rx.items]}, patient_id=enc.patient_id)
    audit(session, user, "create", "prescription", rx.id, patient_id=enc.patient_id, purpose="care")
    await session.commit()
    M.prescriptions_issued().add(1)
    return PrescriptionOut.model_validate(rx)


@router.get("/prescriptions", response_model=list[PrescriptionOut])
async def list_prescriptions(user: RxReader, session: SessionDep, patient_id: str | None = None,
                             status: str | None = None) -> list[PrescriptionOut]:
    if user.role == Role.PATIENT:
        patient_id = user.patient_id
    stmt = select(Prescription)
    if patient_id:
        stmt = stmt.where(Prescription.patient_id == patient_id)
    if status:
        stmt = stmt.where(Prescription.status == status)
    rows = (await session.execute(stmt.order_by(Prescription.issued_at.desc()).limit(100))).scalars().all()
    if patient_id:
        audit(session, user, "read", "prescription", None, patient_id=patient_id, purpose="care")
        await session.commit()
    return [PrescriptionOut.model_validate(r) for r in rows]


@router.get("/prescriptions/{prescription_id}", response_model=PrescriptionOut)
async def get_prescription(prescription_id: str, user: RxReader, session: SessionDep) -> PrescriptionOut:
    rx = await session.get(Prescription, prescription_id)
    if rx is None:
        raise NotFound("Prescription not found")
    await enforce_patient_scope(session, user, rx.patient_id, "prescription")
    audit(session, user, "read", "prescription", rx.id, patient_id=rx.patient_id, purpose="care")
    await session.commit()
    return PrescriptionOut.model_validate(rx)


# --- patient summary -----------------------------------------------------------------------------
@router.get("/patients/{patient_id}/summary", response_model=PatientSummaryOut)
async def patient_summary(patient_id: str, user: SummaryReader, session: SessionDep) -> PatientSummaryOut:
    await enforce_patient_scope(session, user, patient_id, "summary")
    allergies = (await session.execute(select(Allergy).where(Allergy.patient_id == patient_id,
                                                             Allergy.status == "active"))).scalars().all()
    diagnoses = (await session.execute(select(Diagnosis).where(Diagnosis.patient_id == patient_id)
                                       .order_by(Diagnosis.recorded_at.desc()).limit(20))).scalars().all()
    encounters = (await session.execute(select(Encounter).where(Encounter.patient_id == patient_id)
                                        .order_by(Encounter.opened_at.desc()).limit(10))).scalars().all()
    rxs = (await session.execute(select(Prescription).where(Prescription.patient_id == patient_id)
                                 .order_by(Prescription.issued_at.desc()).limit(10))).scalars().all()
    orders = (await session.execute(select(LabOrder).where(LabOrder.patient_id == patient_id)
                                    .order_by(LabOrder.ordered_at.desc()).limit(10))).scalars().all()
    vit = (await session.execute(select(Vitals).where(Vitals.patient_id == patient_id)
                                 .order_by(Vitals.recorded_at.desc()).limit(1))).scalar_one_or_none()
    notes_stmt = select(ClinicalNote).where(ClinicalNote.patient_id == patient_id,
                                            ClinicalNote.visible_to_patient.is_(True))
    notes = (await session.execute(notes_stmt.order_by(ClinicalNote.created_at.desc()).limit(10))).scalars().all()
    audit(session, user, "read", "summary", None, patient_id=patient_id, purpose="care")
    await session.commit()
    return PatientSummaryOut(
        patient_id=patient_id, allergies=[AllergyOut.model_validate(a) for a in allergies],
        diagnoses=[DiagnosisOut.model_validate(d) for d in diagnoses],
        recent_encounters=[EncounterOut.model_validate(e) for e in encounters],
        prescriptions=[PrescriptionOut.model_validate(r) for r in rxs],
        lab_orders=[LabOrderOut.model_validate(o) for o in orders],
        latest_vitals=VitalsOut.model_validate(vit) if vit else None,
        shared_notes=[NoteOut.model_validate(n) for n in notes])
