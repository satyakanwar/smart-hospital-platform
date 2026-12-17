"""Departments, doctors and staff, weekly schedules and bookable slots (DOC-1)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert

from sh_common.app import SessionDep
from sh_common.audit import audit
from sh_common.auth import Principal, Role, current_principal, require_roles
from sh_common.errors import BusinessRuleViolation, Conflict, Forbidden, NotFound
from sh_common.db import new_id
from sh_common.messaging import publish_event
from sh_common.schemas import Page, PageDep

from ..config import settings
from ..models import Department, Slot, StaffMember, WeeklySchedule
from ..schemas import (BlockSlot, DepartmentIn, DepartmentOut, GenerateSlots, ScheduleEntry, ScheduleOut, SlotOut,
                       SlotWithDoctor, StaffIn, StaffOut, StaffUpdate)

router = APIRouter(prefix="/v1", tags=["staff"])
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN))]
Authenticated = Annotated[Principal, Depends(current_principal)]
TZ = ZoneInfo(settings.hospital_timezone)


# --- departments -------------------------------------------------------------------------------
@router.get("/departments", response_model=list[DepartmentOut])
async def list_departments(session: SessionDep) -> list[DepartmentOut]:
    rows = (await session.execute(select(Department).where(Department.active).order_by(Department.name))).scalars()
    return [DepartmentOut.model_validate(d) for d in rows]


@router.post("/departments", response_model=DepartmentOut, status_code=201)
async def create_department(body: DepartmentIn, admin: Admin, session: SessionDep) -> DepartmentOut:
    if (await session.execute(select(Department).where(Department.code == body.code))).first():
        raise Conflict("Department code already exists")
    dept = Department(**body.model_dump())
    session.add(dept)
    audit(session, admin, "create", "department", None, purpose="admin")
    await session.commit()
    return DepartmentOut.model_validate(dept)


# --- staff and doctors ---------------------------------------------------------------------------
@router.get("/doctors", response_model=list[StaffOut])
async def list_doctors(_: Authenticated, session: SessionDep, department: str | None = None,
                       q: str | None = Query(default=None, max_length=80)) -> list[StaffOut]:
    stmt = select(StaffMember).where(StaffMember.kind == "doctor", StaffMember.active)
    if department:
        stmt = stmt.join(Department, Department.id == StaffMember.department_id).where(
            (Department.code == department.upper()) | (Department.id == department))
    if q:
        stmt = stmt.where(func.lower(StaffMember.last_name).like(f"{q.lower()}%")
                          | func.lower(StaffMember.specialty).like(f"%{q.lower()}%"))
    return [StaffOut.model_validate(s) for s in (await session.execute(stmt.order_by(StaffMember.last_name))).scalars()]


@router.get("/staff", response_model=Page[StaffOut])
async def list_staff(_: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.RECEPTIONIST, Role.NURSE,
                                                                   Role.DOCTOR))],
                     session: SessionDep, page: PageDep, kind: str | None = None) -> Page[StaffOut]:
    stmt = select(StaffMember)
    if kind:
        stmt = stmt.where(StaffMember.kind == kind)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(StaffMember.kind, StaffMember.last_name)
                                  .limit(page.limit).offset(page.offset))).scalars()
    return Page(items=[StaffOut.model_validate(s) for s in rows], total=total, limit=page.limit, offset=page.offset)


@router.get("/staff/{staff_id}", response_model=StaffOut)
async def get_staff(staff_id: str, _: Authenticated, session: SessionDep) -> StaffOut:
    member = await session.get(StaffMember, staff_id)
    if member is None:
        raise NotFound("Staff member not found")
    return StaffOut.model_validate(member)


@router.post("/staff", response_model=StaffOut, status_code=201)
async def create_staff(body: StaffIn, admin: Admin, session: SessionDep) -> StaffOut:
    if body.department_id and await session.get(Department, body.department_id) is None:
        raise NotFound("Department not found")
    member = StaffMember(**body.model_dump())
    session.add(member)
    await session.flush()
    audit(session, admin, "create", "staff", member.id, purpose="admin")
    await session.commit()
    return StaffOut.model_validate(member)


@router.patch("/staff/{staff_id}", response_model=StaffOut)
async def update_staff(staff_id: str, body: StaffUpdate, admin: Admin, session: SessionDep) -> StaffOut:
    member = await session.get(StaffMember, staff_id)
    if member is None:
        raise NotFound("Staff member not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(member, k, v)
    audit(session, admin, "update", "staff", member.id, purpose="admin")
    await session.commit()
    return StaffOut.model_validate(member)


# --- schedules and slots -------------------------------------------------------------------------
@router.get("/doctors/{doctor_id}/schedule", response_model=list[ScheduleOut])
async def get_schedule(doctor_id: str, _: Authenticated, session: SessionDep) -> list[ScheduleOut]:
    rows = (await session.execute(select(WeeklySchedule).where(WeeklySchedule.doctor_id == doctor_id)
                                  .order_by(WeeklySchedule.weekday, WeeklySchedule.start_time))).scalars()
    return [ScheduleOut.model_validate(r) for r in rows]


@router.put("/doctors/{doctor_id}/schedule", response_model=list[ScheduleOut])
async def set_schedule(doctor_id: str, body: list[ScheduleEntry], admin: Admin,
                       session: SessionDep) -> list[ScheduleOut]:
    doctor = await session.get(StaffMember, doctor_id)
    if doctor is None or doctor.kind != "doctor":
        raise NotFound("Doctor not found")
    await session.execute(delete(WeeklySchedule).where(WeeklySchedule.doctor_id == doctor_id))
    for e in body:
        session.add(WeeklySchedule(doctor_id=doctor_id, **e.model_dump()))
    audit(session, admin, "update", "schedule", doctor_id, purpose="admin")
    await session.commit()
    return await get_schedule(doctor_id, admin, session)


@router.post("/slots/generate")
async def generate_slots(body: GenerateSlots, admin: Admin, session: SessionDep) -> dict:
    stmt = select(WeeklySchedule, StaffMember).join(StaffMember, StaffMember.id == WeeklySchedule.doctor_id).where(
        StaffMember.active)
    if body.doctor_id:
        stmt = stmt.where(WeeklySchedule.doctor_id == body.doctor_id)
    rows = (await session.execute(stmt)).all()
    created = 0
    for offset in range(body.days):
        day = body.from_date + timedelta(days=offset)
        for sched, doctor in rows:
            if sched.weekday != day.weekday():
                continue
            start = datetime.combine(day, sched.start_time, TZ)
            end_of_block = datetime.combine(day, sched.end_time, TZ)
            while start + timedelta(minutes=sched.slot_minutes) <= end_of_block:
                res = await session.execute(insert(Slot).values(
                    id=new_id(), doctor_id=doctor.id, department_id=doctor.department_id,
                    start_at=start.astimezone(timezone.utc),
                    end_at=(start + timedelta(minutes=sched.slot_minutes)).astimezone(timezone.utc), status="free",
                ).on_conflict_do_nothing(index_elements=["doctor_id", "start_at"]))
                created += res.rowcount
                start += timedelta(minutes=sched.slot_minutes)
    if created:
        publish_event(session, "SlotsPublished", {"from_date": body.from_date.isoformat(), "days": body.days,
                                                  "doctor_id": body.doctor_id, "created": created})
    await session.commit()
    return {"created": created}


async def _slot_rows(session, stmt) -> list[SlotWithDoctor]:
    rows = (await session.execute(stmt.join(StaffMember, StaffMember.id == Slot.doctor_id)
                                  .join(Department, Department.id == Slot.department_id)
                                  .add_columns(StaffMember.first_name, StaffMember.last_name, Department.code,
                                               Department.name))).all()
    return [SlotWithDoctor(**SlotOut.model_validate(r[0]).model_dump(), doctor_name=f"Dr {r[1]} {r[2]}",
                           department_code=r[3], department_name=r[4]) for r in rows]


@router.get("/slots", response_model=list[SlotWithDoctor])
async def search_slots(_: Authenticated, session: SessionDep, department: str | None = None,
                       doctor_id: str | None = None, on: date | None = Query(default=None, alias="date"),
                       part_of_day: str | None = Query(default=None, pattern="^(morning|afternoon|evening)$"),
                       status: str = Query(default="free", pattern="^(free|booked|blocked|any)$"),
                       limit: int = Query(default=50, ge=1, le=200)) -> list[SlotWithDoctor]:
    now = datetime.now(timezone.utc)
    stmt = select(Slot).where(Slot.start_at > now)
    if status != "any":
        stmt = stmt.where(Slot.status == status)
    if doctor_id:
        stmt = stmt.where(Slot.doctor_id == doctor_id)
    if department:
        dept = (await session.execute(select(Department).where(
            (Department.code == department.upper()) | (Department.id == department)))).scalar_one_or_none()
        if dept is None:
            return []
        stmt = stmt.where(Slot.department_id == dept.id)
    if on:
        start = datetime.combine(on, datetime.min.time(), TZ)
        stmt = stmt.where(and_(Slot.start_at >= start, Slot.start_at < start + timedelta(days=1)))
    if part_of_day:
        hours = {"morning": (6, 12), "afternoon": (12, 17), "evening": (17, 22)}[part_of_day]
        local_hour = func.extract("hour", func.timezone(settings.hospital_timezone, Slot.start_at))
        stmt = stmt.where(local_hour >= hours[0], local_hour < hours[1])
    return await _slot_rows(session, stmt.order_by(Slot.start_at).limit(limit))


@router.get("/slots/{slot_id}", response_model=SlotWithDoctor)
async def get_slot(slot_id: str, _: Authenticated, session: SessionDep) -> SlotWithDoctor:
    rows = await _slot_rows(session, select(Slot).where(Slot.id == slot_id))
    if not rows:
        raise NotFound("Slot not found")
    return rows[0]


@router.post("/slots/{slot_id}/block", response_model=SlotOut)
async def block_slot(slot_id: str, body: BlockSlot, session: SessionDep,
                     user: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.DOCTOR))]) -> SlotOut:
    slot = await session.get(Slot, slot_id, with_for_update=True)
    if slot is None:
        raise NotFound("Slot not found")
    if user.role == Role.DOCTOR and user.staff_id != slot.doctor_id:
        raise Forbidden("Doctors may only block their own slots")
    if slot.status == "blocked":
        raise BusinessRuleViolation("Slot already blocked")
    previous_appointment = slot.appointment_id
    slot.status, slot.block_reason = "blocked", body.reason
    publish_event(session, "SlotBlocked", {"slot_id": slot.id, "doctor_id": slot.doctor_id,
                                           "appointment_id": previous_appointment})
    audit(session, user, "update", "slot", slot.id, purpose="block")
    await session.commit()
    return SlotOut.model_validate(slot)
