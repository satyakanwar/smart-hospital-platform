"""Wards, beds, admission, transfer, discharge and occupancy (BED-1)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from sh_common.app import SessionDep
from sh_common.audit import audit
from sh_common.auth import Principal, Role, require_roles
from sh_common.errors import BusinessRuleViolation, Conflict, NotFound
from sh_common.messaging import publish_event
from sh_common.metrics import M

from ..models import Admission, Bed, Transfer, Ward
from ..schemas import (AdmissionIn, AdmissionOut, BedOut, BedsIn, BedStatus, Occupancy, TransferIn, WardIn,
                       WardOccupancy, WardOut)

router = APIRouter(prefix="/v1", tags=["beds"])
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN))]
BedManager = Annotated[Principal, Depends(require_roles(Role.NURSE, Role.ADMIN))]
BedReader = Annotated[Principal, Depends(require_roles(Role.NURSE, Role.ADMIN, Role.DOCTOR, Role.RECEPTIONIST,
                                                       Role.SERVICE))]


@router.post("/wards", response_model=WardOut, status_code=201)
async def create_ward(body: WardIn, admin: Admin, session: SessionDep) -> WardOut:
    if (await session.execute(select(Ward).where(Ward.code == body.code))).first():
        raise Conflict("Ward code exists")
    ward = Ward(**body.model_dump())
    session.add(ward)
    await session.commit()
    await session.refresh(ward, ["beds"])
    return WardOut.model_validate(ward)


@router.post("/wards/{ward_id}/beds", response_model=WardOut, status_code=201)
async def add_beds(ward_id: str, body: BedsIn, admin: Admin, session: SessionDep) -> WardOut:
    ward = await session.get(Ward, ward_id)
    if ward is None:
        raise NotFound("Ward not found")
    for label in body.labels:
        session.add(Bed(ward_id=ward.id, label=label))
    try:
        await session.commit()
    except IntegrityError as exc:
        raise Conflict("Bed label already exists in this ward") from exc
    await session.refresh(ward, ["beds"])
    return WardOut.model_validate(ward)


@router.get("/wards", response_model=list[WardOut])
async def list_wards(_: BedReader, session: SessionDep) -> list[WardOut]:
    return [WardOut.model_validate(w) for w in (await session.execute(select(Ward).order_by(Ward.code))).scalars()]


@router.get("/beds", response_model=list[BedOut])
async def list_beds(_: BedReader, session: SessionDep, ward_id: str | None = None,
                    status: str | None = None) -> list[BedOut]:
    stmt = select(Bed)
    if ward_id:
        stmt = stmt.where(Bed.ward_id == ward_id)
    if status:
        stmt = stmt.where(Bed.status == status)
    return [BedOut.model_validate(b) for b in (await session.execute(stmt.order_by(Bed.label))).scalars()]


@router.put("/beds/{bed_id}/status", response_model=BedOut)
async def set_bed_status(bed_id: str, body: BedStatus, user: BedManager, session: SessionDep) -> BedOut:
    bed = await session.get(Bed, bed_id, with_for_update=True)
    if bed is None:
        raise NotFound("Bed not found")
    if bed.status == "occupied":
        raise BusinessRuleViolation("Bed is occupied; discharge or transfer the patient first")
    bed.status = body.status
    audit(session, user, "update", "bed", bed.id, purpose="bed_status")
    await session.commit()
    await _publish_occupancy(session)
    return BedOut.model_validate(bed)


async def occupancy_snapshot(session) -> Occupancy:
    wards = (await session.execute(select(Ward).order_by(Ward.code))).scalars().all()
    rows = []
    for w in wards:
        counts = {s: sum(1 for b in w.beds if b.status == s) for s in ("occupied", "available", "cleaning",
                                                                     "maintenance")}
        total = len(w.beds)
        rows.append(WardOccupancy(ward_id=w.id, ward_code=w.code, ward_name=w.name, ward_type=w.ward_type,
                                  total=total, **counts,
                                  occupancy_ratio=round(counts["occupied"] / total, 3) if total else 0.0))
    total = sum(r.total for r in rows)
    occ = sum(r.occupied for r in rows)
    return Occupancy(total_beds=total, occupied=occ, available=sum(r.available for r in rows),
                     occupancy_ratio=round(occ / total, 3) if total else 0.0, wards=rows)


async def _publish_occupancy(session) -> None:
    snap = await occupancy_snapshot(session)
    for w in snap.wards:
        M.beds_occupancy_ratio().set(w.occupancy_ratio, {"ward": w.ward_code})


@router.get("/occupancy", response_model=Occupancy)
async def occupancy(_: BedReader, session: SessionDep) -> Occupancy:
    return await occupancy_snapshot(session)


@router.post("/admissions", response_model=AdmissionOut, status_code=201)
async def admit(body: AdmissionIn, user: BedManager, session: SessionDep) -> AdmissionOut:
    bed = await session.get(Bed, body.bed_id, with_for_update=True)
    if bed is None:
        raise NotFound("Bed not found")
    if bed.status != "available":
        raise Conflict(f"Bed is {bed.status}", code="BED_UNAVAILABLE")
    ward = await session.get(Ward, bed.ward_id)
    adm = Admission(patient_id=body.patient_id, bed_id=bed.id, ward_id=bed.ward_id,
                    attending_doctor_id=body.attending_doctor_id, reason=body.reason,
                    expected_discharge=body.expected_discharge)
    session.add(adm)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("Patient is already admitted, or the bed was just taken", code="ADMISSION_CONFLICT") from exc
    bed.status = "occupied"
    publish_event(session, "PatientAdmitted", {
        "admission_id": adm.id, "patient_id": adm.patient_id, "bed_id": bed.id, "ward_code": ward.code,
        "ward_type": ward.ward_type, "attending_doctor_id": adm.attending_doctor_id,
        "admitted_at": adm.admitted_at.isoformat()}, patient_id=adm.patient_id)
    audit(session, user, "create", "admission", adm.id, patient_id=adm.patient_id, purpose="admission")
    await session.commit()
    await _publish_occupancy(session)
    return AdmissionOut.model_validate(adm)


async def _admission(session, admission_id: str) -> Admission:
    adm = await session.get(Admission, admission_id, with_for_update=True)
    if adm is None:
        raise NotFound("Admission not found")
    if adm.status != "admitted":
        raise BusinessRuleViolation(f"Admission is {adm.status}")
    return adm


@router.post("/admissions/{admission_id}/transfer", response_model=AdmissionOut)
async def transfer(admission_id: str, body: TransferIn, user: BedManager, session: SessionDep) -> AdmissionOut:
    adm = await _admission(session, admission_id)
    new_bed = await session.get(Bed, body.to_bed_id, with_for_update=True)
    if new_bed is None or new_bed.status != "available":
        raise Conflict("Target bed is not available", code="BED_UNAVAILABLE")
    old_bed = await session.get(Bed, adm.bed_id, with_for_update=True)
    old_bed.status = "cleaning"
    session.add(Transfer(admission_id=adm.id, from_bed_id=old_bed.id, to_bed_id=new_bed.id,
                         transferred_by=user.sub))
    adm.bed_id, adm.ward_id, new_bed.status = new_bed.id, new_bed.ward_id, "occupied"
    publish_event(session, "PatientTransferred", {"admission_id": adm.id, "patient_id": adm.patient_id,
                                                  "from_bed_id": old_bed.id, "to_bed_id": new_bed.id},
                  patient_id=adm.patient_id)
    audit(session, user, "update", "admission", adm.id, patient_id=adm.patient_id, purpose="transfer")
    await session.commit()
    await _publish_occupancy(session)
    return AdmissionOut.model_validate(adm)


async def _close(session, user, admission_id: str, status: str) -> Admission:
    adm = await _admission(session, admission_id)
    bed = await session.get(Bed, adm.bed_id, with_for_update=True)
    ward = await session.get(Ward, adm.ward_id)
    adm.status, adm.discharged_at = status, datetime.now(timezone.utc)
    bed.status = "cleaning"
    publish_event(session, "PatientDischarged", {
        "admission_id": adm.id, "patient_id": adm.patient_id, "bed_id": bed.id, "ward_code": ward.code,
        "discharged_at": adm.discharged_at.isoformat(), "cancelled": status == "cancelled"},
        patient_id=adm.patient_id)
    audit(session, user, "update", "admission", adm.id, patient_id=adm.patient_id, purpose=status)
    await session.commit()
    await _publish_occupancy(session)
    return adm


@router.post("/admissions/{admission_id}/discharge", response_model=AdmissionOut)
async def discharge(admission_id: str, session: SessionDep, user: Annotated[Principal, Depends(require_roles(
        Role.NURSE, Role.ADMIN, Role.DOCTOR))]) -> AdmissionOut:
    return AdmissionOut.model_validate(await _close(session, user, admission_id, "discharged"))


@router.post("/admissions/{admission_id}/cancel", response_model=AdmissionOut)
async def cancel(admission_id: str, user: BedManager, session: SessionDep) -> AdmissionOut:
    """Saga compensation: releases the bed; Billing voids the stay's open charges."""
    return AdmissionOut.model_validate(await _close(session, user, admission_id, "cancelled"))


@router.get("/admissions", response_model=list[AdmissionOut])
async def list_admissions(_: BedReader, session: SessionDep, status: str | None = "admitted",
                          patient_id: str | None = None) -> list[AdmissionOut]:
    stmt = select(Admission)
    if status:
        stmt = stmt.where(Admission.status == status)
    if patient_id:
        stmt = stmt.where(Admission.patient_id == patient_id)
    rows = (await session.execute(stmt.order_by(Admission.admitted_at.desc()).limit(300))).scalars()
    return [AdmissionOut.model_validate(a) for a in rows]


@router.get("/admissions/{admission_id}", response_model=AdmissionOut)
async def get_admission(admission_id: str, _: BedReader, session: SessionDep) -> AdmissionOut:
    adm = await session.get(Admission, admission_id)
    if adm is None:
        raise NotFound("Admission not found")
    return AdmissionOut.model_validate(adm)
