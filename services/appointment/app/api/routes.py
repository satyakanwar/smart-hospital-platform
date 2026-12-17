"""Booking, rescheduling, cancellation, check-in, consultation flow and waiting list (APP-1..3)."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from sh_common.app import SessionDep
from sh_common.audit import audit, enforce_patient_scope
from sh_common.auth import Principal, Role, require_roles
from sh_common.errors import AppError, BusinessRuleViolation, Conflict, NotFound, ValidationFailed
from sh_common.http_client import ServiceClient
from sh_common.messaging import publish_event
from sh_common.metrics import M
from sh_common.schemas import Page, PageDep

from ..config import settings
from ..models import Appointment, WaitlistEntry
from ..schemas import (AppointmentOut, BookRequest, CancelRequest, DayStats, RescheduleRequest, WaitlistIn,
                       WaitlistOut)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["appointments"])
TZ = ZoneInfo(settings.hospital_timezone)

Booker = Annotated[Principal, Depends(require_roles(Role.PATIENT, Role.RECEPTIONIST))]
Reader = Annotated[Principal, Depends(require_roles(Role.PATIENT, Role.RECEPTIONIST, Role.DOCTOR, Role.NURSE,
                                                    Role.ADMIN, Role.BILLING))]
Reception = Annotated[Principal, Depends(require_roles(Role.RECEPTIONIST))]
Clinician = Annotated[Principal, Depends(require_roles(Role.DOCTOR))]


def staff_client() -> ServiceClient:
    return ServiceClient("staff-service", settings.staff_url)


def _event_data(a: Appointment) -> dict:
    return {"appointment_id": a.id, "patient_id": a.patient_id, "doctor_id": a.doctor_id, "doctor_name": a.doctor_name,
            "department_code": a.department_code, "slot_id": a.slot_id, "slot": a.start_at.isoformat(),
            "channel": a.channel}


async def _get(session, appointment_id: str, lock: bool = False) -> Appointment:
    appt = await session.get(Appointment, appointment_id, with_for_update=lock)
    if appt is None:
        raise NotFound("Appointment not found")
    return appt


async def _fetch_free_slot(slot_id: str) -> dict:
    slot = await staff_client().get(f"/v1/slots/{slot_id}")
    if slot["status"] == "blocked":
        raise AppError("Slot is not available", code="SLOT_UNAVAILABLE", status=409)
    if datetime.fromisoformat(slot["start_at"]) <= datetime.now(timezone.utc):
        raise ValidationFailed("Slot is in the past")
    return slot


async def _patient_clash(session, patient_id: str, start: datetime, exclude: str | None = None) -> bool:
    stmt = select(Appointment.id).where(Appointment.patient_id == patient_id, Appointment.start_at == start,
                                        Appointment.status.in_(("booked", "checked_in")))
    if exclude:
        stmt = stmt.where(Appointment.id != exclude)
    return (await session.execute(stmt)).first() is not None


async def _offer_to_waitlist(session, slot_id: str, department_code: str, doctor_id: str) -> None:
    entry = (await session.execute(select(WaitlistEntry).where(
        WaitlistEntry.status == "waiting", WaitlistEntry.department_code == department_code,
        (WaitlistEntry.doctor_id.is_(None)) | (WaitlistEntry.doctor_id == doctor_id))
        .order_by(WaitlistEntry.created_at).limit(1).with_for_update(skip_locked=True))).scalar_one_or_none()
    if entry:
        entry.status, entry.offered_slot_id, entry.offered_at = "offered", slot_id, datetime.now(timezone.utc)
        log.info("waitlist.offered", extra={"department": department_code})


@router.post("/appointments", response_model=AppointmentOut, status_code=201)
async def book(body: BookRequest, user: Booker, session: SessionDep) -> AppointmentOut:
    if user.role == Role.PATIENT:
        patient_id = user.patient_id
        channel = body.channel if body.channel in ("portal", "agent") else "portal"
    else:
        if not body.patient_id:
            raise ValidationFailed("patient_id is required")
        patient_id, channel = body.patient_id, "reception"
    slot = await _fetch_free_slot(body.slot_id)
    start = datetime.fromisoformat(slot["start_at"])
    if await _patient_clash(session, patient_id, start):
        raise Conflict("Patient already has an appointment at this time", code="PATIENT_CLASH")
    appt = Appointment(patient_id=patient_id, doctor_id=slot["doctor_id"], doctor_name=slot["doctor_name"],
                       department_id=slot["department_id"], department_code=slot["department_code"],
                       slot_id=slot["id"], start_at=start, end_at=datetime.fromisoformat(slot["end_at"]),
                       channel=channel, reason=body.reason, booked_by_role=user.role)
    session.add(appt)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        log.info("appointment.slot_taken", extra={"error_code": "DB_CONFLICT"})
        raise Conflict("This slot has just been booked by someone else", code="SLOT_TAKEN") from exc
    publish_event(session, "AppointmentBooked", _event_data(appt), patient_id=patient_id)
    audit(session, user, "create", "appointment", appt.id, patient_id=patient_id, purpose="booking")
    await session.commit()
    M.appointments_booked().add(1, {"channel": channel, "department": appt.department_code})
    log.info("appointment.booked", extra={"channel": channel, "department": appt.department_code})
    return AppointmentOut.model_validate(appt)


@router.get("/appointments", response_model=Page[AppointmentOut])
async def list_appointments(user: Reader, session: SessionDep, page: PageDep, patient_id: str | None = None,
                            doctor_id: str | None = None, on: date | None = Query(default=None, alias="date"),
                            status: str | None = None, upcoming: bool = False) -> Page[AppointmentOut]:
    stmt = select(Appointment)
    if user.role == Role.PATIENT:
        stmt = stmt.where(Appointment.patient_id == user.patient_id)
    elif patient_id:
        stmt = stmt.where(Appointment.patient_id == patient_id)
    if user.role == Role.DOCTOR and not patient_id and not doctor_id:
        doctor_id = user.staff_id
    if doctor_id:
        stmt = stmt.where(Appointment.doctor_id == doctor_id)
    if on:
        start = datetime.combine(on, datetime.min.time(), TZ)
        stmt = stmt.where(Appointment.start_at >= start, Appointment.start_at < start + timedelta(days=1))
    if status:
        stmt = stmt.where(Appointment.status.in_(status.split(",")))
    if upcoming:
        stmt = stmt.where(Appointment.start_at >= datetime.now(timezone.utc))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    order = Appointment.start_at.asc() if (on or upcoming) else Appointment.start_at.desc()
    rows = (await session.execute(stmt.order_by(order).limit(page.limit).offset(page.offset))).scalars()
    return Page(items=[AppointmentOut.model_validate(a) for a in rows], total=total, limit=page.limit,
                offset=page.offset)


@router.get("/appointments/stats", response_model=DayStats)
async def stats(_: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE, Role.RECEPTIONIST))],
                session: SessionDep, on: date | None = Query(default=None, alias="date")) -> DayStats:
    day = on or datetime.now(TZ).date()
    start = datetime.combine(day, datetime.min.time(), TZ)
    rows = (await session.execute(select(Appointment).where(Appointment.start_at >= start,
                                                            Appointment.start_at < start + timedelta(days=1)))).scalars().all()
    by = lambda attr: {k: sum(1 for r in rows if getattr(r, attr) == k) for k in {getattr(r, attr) for r in rows}}
    finished = [r for r in rows if r.status in ("completed", "in_consultation", "no_show")]
    no_shows = sum(1 for r in rows if r.status == "no_show")
    waits = [(r.consultation_started_at - r.checked_in_at).total_seconds() / 60 for r in rows
             if r.checked_in_at and r.consultation_started_at]
    return DayStats(date=day, total=len(rows), by_status=by("status"), by_channel=by("channel"),
                    by_department=by("department_code"),
                    no_show_rate=round(no_shows / len(finished), 3) if finished else 0.0,
                    avg_wait_minutes=round(sum(waits) / len(waits), 1) if waits else None,
                    waiting_now=sum(1 for r in rows if r.status == "checked_in"))


@router.get("/appointments/{appointment_id}", response_model=AppointmentOut)
async def get_appointment(appointment_id: str, user: Reader, session: SessionDep) -> AppointmentOut:
    appt = await _get(session, appointment_id)
    await enforce_patient_scope(session, user, appt.patient_id, "appointment")
    return AppointmentOut.model_validate(appt)


@router.put("/appointments/{appointment_id}/reschedule", response_model=AppointmentOut)
async def reschedule(appointment_id: str, body: RescheduleRequest, user: Booker,
                     session: SessionDep) -> AppointmentOut:
    appt = await _get(session, appointment_id, lock=True)
    await enforce_patient_scope(session, user, appt.patient_id, "appointment")
    if appt.status != "booked":
        raise BusinessRuleViolation(f"Cannot reschedule an appointment that is {appt.status}")
    slot = await _fetch_free_slot(body.new_slot_id)
    start = datetime.fromisoformat(slot["start_at"])
    if await _patient_clash(session, appt.patient_id, start, exclude=appt.id):
        raise Conflict("Patient already has an appointment at this time", code="PATIENT_CLASH")
    old_slot = appt.slot_id
    appt.slot_id, appt.start_at, appt.end_at = slot["id"], start, datetime.fromisoformat(slot["end_at"])
    appt.doctor_id, appt.doctor_name = slot["doctor_id"], slot["doctor_name"]
    appt.department_id, appt.department_code = slot["department_id"], slot["department_code"]
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("The new slot has just been booked", code="SLOT_TAKEN") from exc
    publish_event(session, "AppointmentRescheduled", {**_event_data(appt), "old_slot_id": old_slot},
                  patient_id=appt.patient_id)
    await _offer_to_waitlist(session, old_slot, appt.department_code, appt.doctor_id)
    audit(session, user, "update", "appointment", appt.id, patient_id=appt.patient_id, purpose="reschedule")
    await session.commit()
    return AppointmentOut.model_validate(appt)


async def _cancel(session, appt: Appointment, reason: str) -> None:
    appt.status, appt.cancelled_reason = "cancelled", reason
    publish_event(session, "AppointmentCancelled", {**_event_data(appt), "reason": reason},
                  patient_id=appt.patient_id)
    await _offer_to_waitlist(session, appt.slot_id, appt.department_code, appt.doctor_id)


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
async def cancel(appointment_id: str, body: CancelRequest, user: Booker, session: SessionDep) -> AppointmentOut:
    appt = await _get(session, appointment_id, lock=True)
    await enforce_patient_scope(session, user, appt.patient_id, "appointment")
    if appt.status != "booked":
        raise BusinessRuleViolation(f"Cannot cancel an appointment that is {appt.status}")
    await _cancel(session, appt, body.reason)
    audit(session, user, "update", "appointment", appt.id, patient_id=appt.patient_id, purpose="cancel")
    await session.commit()
    return AppointmentOut.model_validate(appt)


async def _transition(session, appointment_id: str, frm: tuple[str, ...], to: str) -> Appointment:
    appt = await _get(session, appointment_id, lock=True)
    if appt.status not in frm:
        raise BusinessRuleViolation(f"Appointment is {appt.status}; expected {', '.join(frm)}")
    appt.status = to
    return appt


@router.post("/appointments/{appointment_id}/checkin", response_model=AppointmentOut)
async def check_in(appointment_id: str, user: Reception, session: SessionDep) -> AppointmentOut:
    appt = await _transition(session, appointment_id, ("booked",), "checked_in")
    appt.checked_in_at = datetime.now(timezone.utc)
    publish_event(session, "PatientCheckedIn", {**_event_data(appt), "time": appt.checked_in_at.isoformat()},
                  patient_id=appt.patient_id)
    audit(session, user, "update", "appointment", appt.id, patient_id=appt.patient_id, purpose="check_in")
    await session.commit()
    return AppointmentOut.model_validate(appt)


@router.post("/appointments/{appointment_id}/start", response_model=AppointmentOut)
async def start_consultation(appointment_id: str, user: Clinician, session: SessionDep) -> AppointmentOut:
    appt = await _transition(session, appointment_id, ("checked_in",), "in_consultation")
    appt.consultation_started_at = datetime.now(timezone.utc)
    M.opd_wait_ms().record((appt.consultation_started_at - appt.checked_in_at).total_seconds() * 1000,
                           {"department": appt.department_code})
    audit(session, user, "update", "appointment", appt.id, patient_id=appt.patient_id, purpose="consultation")
    await session.commit()
    return AppointmentOut.model_validate(appt)


@router.post("/appointments/{appointment_id}/complete", response_model=AppointmentOut)
async def complete(appointment_id: str, user: Clinician, session: SessionDep) -> AppointmentOut:
    appt = await _transition(session, appointment_id, ("in_consultation",), "completed")
    appt.completed_at = datetime.now(timezone.utc)
    audit(session, user, "update", "appointment", appt.id, patient_id=appt.patient_id, purpose="consultation")
    await session.commit()
    return AppointmentOut.model_validate(appt)


@router.post("/appointments/{appointment_id}/no-show", response_model=AppointmentOut)
async def no_show(appointment_id: str, user: Reception, session: SessionDep) -> AppointmentOut:
    appt = await _transition(session, appointment_id, ("booked",), "no_show")
    publish_event(session, "AppointmentNoShow", _event_data(appt), patient_id=appt.patient_id)
    M.appointments_noshow().add(1, {"department": appt.department_code})
    audit(session, user, "update", "appointment", appt.id, patient_id=appt.patient_id, purpose="no_show")
    await session.commit()
    return AppointmentOut.model_validate(appt)


# --- waiting list --------------------------------------------------------------------------------
@router.post("/waitlist", response_model=WaitlistOut, status_code=201)
async def join_waitlist(body: WaitlistIn, user: Booker, session: SessionDep) -> WaitlistOut:
    patient_id = user.patient_id if user.role == Role.PATIENT else body.patient_id
    if not patient_id:
        raise ValidationFailed("patient_id is required")
    entry = WaitlistEntry(patient_id=patient_id, department_code=body.department_code.upper(),
                          doctor_id=body.doctor_id, preferred_date=body.preferred_date)
    session.add(entry)
    await session.commit()
    return WaitlistOut.model_validate(entry)


@router.get("/waitlist", response_model=list[WaitlistOut])
async def list_waitlist(user: Booker, session: SessionDep) -> list[WaitlistOut]:
    stmt = select(WaitlistEntry).where(WaitlistEntry.status.in_(("waiting", "offered")))
    if user.role == Role.PATIENT:
        stmt = stmt.where(WaitlistEntry.patient_id == user.patient_id)
    return [WaitlistOut.model_validate(w) for w in (await session.execute(stmt.order_by(WaitlistEntry.created_at))).scalars()]


@router.post("/waitlist/{entry_id}/accept", response_model=AppointmentOut, status_code=201)
async def accept_offer(entry_id: str, user: Booker, session: SessionDep) -> AppointmentOut:
    entry = await session.get(WaitlistEntry, entry_id, with_for_update=True)
    if entry is None or entry.status != "offered" or not entry.offered_slot_id:
        raise NotFound("No open offer")
    await enforce_patient_scope(session, user, entry.patient_id, "waitlist")
    entry.status = "booked"
    slot_id, patient_id = entry.offered_slot_id, entry.patient_id
    await session.commit()
    return await book(BookRequest(slot_id=slot_id, patient_id=patient_id), user, session)
