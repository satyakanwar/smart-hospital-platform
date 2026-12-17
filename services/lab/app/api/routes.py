"""Lab worklist, result entry with reference ranges, critical-value alerts and patient release (LAB-1)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from sh_common.app import SessionDep
from sh_common.audit import audit, enforce_patient_scope
from sh_common.auth import Principal, Role, current_principal, require_roles
from sh_common.errors import BusinessRuleViolation, Forbidden, NotFound, ValidationFailed
from sh_common.messaging import publish_event
from sh_common.metrics import M

from ..models import CriticalAlert, LabOrder, LabResult, TestDefinition
from ..rules import flag_value
from ..schemas import AlertOut, LabStats, OrderOut, ResultsIn, TestIn, TestOut

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["lab"])
Tech = Annotated[Principal, Depends(require_roles(Role.LAB_TECH))]
Doctor = Annotated[Principal, Depends(require_roles(Role.DOCTOR))]
Reader = Annotated[Principal, Depends(require_roles(Role.LAB_TECH, Role.DOCTOR, Role.NURSE, Role.PATIENT))]


@router.get("/tests", response_model=list[TestOut])
async def catalog(_: Annotated[Principal, Depends(current_principal)], session: SessionDep) -> list[TestOut]:
    rows = (await session.execute(select(TestDefinition).order_by(TestDefinition.test_group,
                                                                  TestDefinition.code))).scalars()
    return [TestOut.model_validate(t) for t in rows]


@router.put("/tests/{code}", response_model=TestOut)
async def upsert_test(code: str, body: TestIn, admin: Annotated[Principal, Depends(require_roles(Role.ADMIN))],
                      session: SessionDep) -> TestOut:
    if code != body.code:
        raise ValidationFailed("Code in path and body differ")
    t = await session.get(TestDefinition, code)
    if t is None:
        t = TestDefinition(**body.model_dump())
        session.add(t)
    else:
        for k, v in body.model_dump().items():
            setattr(t, k, v)
    audit(session, admin, "update", "test_catalog", code, purpose="admin")
    await session.commit()
    return TestOut.model_validate(t)


@router.get("/lab/orders", response_model=list[OrderOut])
async def worklist(user: Reader, session: SessionDep,
                   status: str | None = Query(default=None, description="comma-separated statuses"),
                   patient_id: str | None = None, limit: int = Query(default=100, le=500)) -> list[OrderOut]:
    stmt = select(LabOrder)
    if user.role == Role.PATIENT:
        stmt = stmt.where(LabOrder.patient_id == user.patient_id, LabOrder.released_to_patient.is_(True))
    elif patient_id:
        stmt = stmt.where(LabOrder.patient_id == patient_id)
    if user.role == Role.DOCTOR and not patient_id:
        stmt = stmt.where(LabOrder.ordering_doctor_id == (user.staff_id or user.sub))
    if status:
        stmt = stmt.where(LabOrder.status.in_(status.split(",")))
    order = (LabOrder.priority == "stat").desc(), (LabOrder.priority == "urgent").desc(), LabOrder.ordered_at
    rows = (await session.execute(stmt.order_by(*order).limit(limit))).scalars().all()
    return [OrderOut.model_validate(o) for o in rows]


async def _order(session, order_id: str, lock: bool = False) -> LabOrder:
    o = await session.get(LabOrder, order_id, with_for_update=lock)
    if o is None:
        raise NotFound("Lab order not found")
    return o


@router.get("/lab/orders/{order_id}", response_model=OrderOut)
async def get_order(order_id: str, session: SessionDep, user: Annotated[Principal, Depends(require_roles(
        Role.LAB_TECH, Role.DOCTOR, Role.NURSE, Role.PATIENT, Role.SERVICE))]) -> OrderOut:
    """SERVICE access exists for the Lab Results Agent's explanation draft (shown only to the ordering
    doctor for approval); it is audited with its own purpose."""
    o = await _order(session, order_id)
    await enforce_patient_scope(session, user, o.patient_id, "lab_result")
    if user.role == Role.PATIENT and not o.released_to_patient:
        raise Forbidden("Results have not been released by the doctor yet")
    audit(session, user, "read", "lab_result", o.id, patient_id=o.patient_id,
          purpose="agent_explanation_draft" if user.role == Role.SERVICE else "care")
    await session.commit()
    return OrderOut.model_validate(o)


@router.post("/lab/orders/{order_id}/collect", response_model=OrderOut)
async def collect(order_id: str, user: Tech, session: SessionDep) -> OrderOut:
    o = await _order(session, order_id, lock=True)
    if o.status != "ordered":
        raise BusinessRuleViolation(f"Order is {o.status}")
    o.status, o.collected_at = "collected", datetime.now(timezone.utc)
    audit(session, user, "update", "lab_order", o.id, patient_id=o.patient_id, purpose="collection")
    await session.commit()
    return OrderOut.model_validate(o)


@router.post("/lab/orders/{order_id}/results", response_model=OrderOut)
async def enter_results(order_id: str, body: ResultsIn, user: Tech, session: SessionDep) -> OrderOut:
    o = await _order(session, order_id, lock=True)
    if o.status not in ("ordered", "collected", "in_progress"):
        raise BusinessRuleViolation(f"Order is {o.status}")
    codes = {r.test_code.upper() for r in body.results}
    unknown = codes - set(o.tests)
    if unknown:
        raise ValidationFailed(f"Tests not on this order: {sorted(unknown)}")
    catalog = {t.code: t for t in (await session.execute(
        select(TestDefinition).where(TestDefinition.code.in_(codes)))).scalars()}
    now = datetime.now(timezone.utc)
    criticals: list[tuple[LabResult, str]] = []
    abnormal = False
    for r in body.results:
        t = catalog.get(r.test_code.upper())
        if t is None:
            raise ValidationFailed(f"No reference range configured for {r.test_code}")
        flag, critical = flag_value(t, r.value)
        abnormal = abnormal or flag != "normal"
        res = LabResult(order_id=o.id, test_code=t.code, test_name=t.name, value=r.value, unit=t.unit,
                        ref_low=t.ref_low, ref_high=t.ref_high, flag=flag, critical=critical, entered_by=user.sub,
                        entered_at=now)
        session.add(res)
        if critical:
            criticals.append((res, flag))
    await session.flush()
    o.status, o.resulted_at = "resulted", now
    publish_event(session, "LabResultReady", {
        "order_id": o.id, "patient_id": o.patient_id, "encounter_id": o.encounter_id, "result_ref": o.id,
        "abnormal": abnormal, "critical": bool(criticals), "tests": sorted(codes),
        "ordering_doctor_id": o.ordering_doctor_id}, patient_id=o.patient_id)
    for res, flag in criticals:
        alert = CriticalAlert(result_id=res.id, order_id=o.id, patient_id=o.patient_id,
                              doctor_id=o.ordering_doctor_id, test_code=res.test_code, flag=flag, detected_at=now)
        session.add(alert)
        await session.flush()
        # The value itself is not in the event; consumers with access read it from the Lab API.
        publish_event(session, "CriticalLabValueDetected", {
            "alert_id": alert.id, "order_id": o.id, "result_id": res.id, "patient_id": o.patient_id,
            "test": res.test_code, "flag": flag, "ordering_doctor_id": o.ordering_doctor_id,
            "detected_at": now.isoformat()}, patient_id=o.patient_id)
        M.lab_critical_alerts().add(1, {"status": "sent"})
        log.warning("lab.critical_value_detected", extra={"test_code": res.test_code, "flag": flag})
    audit(session, user, "create", "lab_result", o.id, patient_id=o.patient_id, purpose="result_entry")
    await session.commit()
    group = catalog[next(iter(codes))].test_group
    M.lab_turnaround_ms().record((now - o.ordered_at).total_seconds() * 1000, {"test_group": group})
    await session.refresh(o, ["results"])
    return OrderOut.model_validate(o)


@router.post("/lab/orders/{order_id}/release", response_model=OrderOut)
async def release_to_patient(order_id: str, user: Doctor, session: SessionDep) -> OrderOut:
    """The doctor releases results (and any approved explanation) to the patient portal."""
    o = await _order(session, order_id, lock=True)
    if o.status != "resulted":
        raise BusinessRuleViolation("Only resulted orders can be released")
    o.released_to_patient, o.released_at, o.released_by = True, datetime.now(timezone.utc), user.sub
    audit(session, user, "release", "lab_result", o.id, patient_id=o.patient_id, purpose="patient_release")
    await session.commit()
    return OrderOut.model_validate(o)


@router.get("/lab/alerts", response_model=list[AlertOut])
async def alerts(user: Annotated[Principal, Depends(require_roles(Role.DOCTOR, Role.ADMIN, Role.SERVICE))],
                 session: SessionDep, status: str | None = None) -> list[AlertOut]:
    stmt = select(CriticalAlert)
    if user.role == Role.DOCTOR:
        stmt = stmt.where(CriticalAlert.doctor_id == (user.staff_id or user.sub))
    if status:
        stmt = stmt.where(CriticalAlert.status.in_(status.split(",")))
    rows = (await session.execute(stmt.order_by(CriticalAlert.detected_at.desc()).limit(200))).scalars()
    return [AlertOut.model_validate(a) for a in rows]


@router.post("/lab/alerts/{alert_id}/acknowledge", response_model=AlertOut)
async def acknowledge(alert_id: str, user: Doctor, session: SessionDep) -> AlertOut:
    alert = await session.get(CriticalAlert, alert_id, with_for_update=True)
    if alert is None:
        raise NotFound("Alert not found")
    if alert.acknowledged_at:
        return AlertOut.model_validate(alert)
    now = datetime.now(timezone.utc)
    alert.status, alert.acknowledged_at, alert.acknowledged_by = "acknowledged", now, user.sub
    publish_event(session, "CriticalLabValueAcknowledged", {
        "alert_id": alert.id, "order_id": alert.order_id, "acknowledged_by": user.sub,
        "seconds_to_ack": round((now - alert.detected_at).total_seconds(), 1)}, patient_id=alert.patient_id)
    audit(session, user, "acknowledge", "critical_alert", alert.id, patient_id=alert.patient_id, purpose="care")
    await session.commit()
    M.lab_critical_alerts().add(1, {"status": "acknowledged"})
    return AlertOut.model_validate(alert)


@router.get("/lab/stats", response_model=LabStats)
async def stats(_: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE, Role.LAB_TECH))],
                session: SessionDep) -> LabStats:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    pending = (await session.execute(select(func.count()).select_from(LabOrder).where(
        LabOrder.status.in_(("ordered", "collected", "in_progress"))))).scalar_one()
    done = (await session.execute(select(LabOrder).where(LabOrder.resulted_at >= since))).scalars().all()
    tests = {t.code: t.test_group for t in (await session.execute(select(TestDefinition))).scalars()}
    by_group: dict[str, list[float]] = {}
    for o in done:
        g = tests.get(o.tests[0], "other")
        by_group.setdefault(g, []).append((o.resulted_at - o.ordered_at).total_seconds() / 60)
    all_t = [x for v in by_group.values() for x in v]
    counts = dict((await session.execute(select(CriticalAlert.status, func.count()).where(
        CriticalAlert.detected_at >= since).group_by(CriticalAlert.status))).all())
    return LabStats(pending=pending, resulted_today=len(done),
                    avg_turnaround_minutes=round(sum(all_t) / len(all_t), 1) if all_t else None,
                    turnaround_by_group={g: round(sum(v) / len(v), 1) for g, v in by_group.items()},
                    critical_alerts=counts)
