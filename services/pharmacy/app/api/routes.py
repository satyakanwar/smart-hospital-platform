"""Formulary, stock, verification queue with safety warnings, and dispensing (PHA-1)."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select

from sh_common.app import SessionDep
from sh_common.audit import audit
from sh_common.auth import Principal, Role, current_principal, require_roles
from sh_common.errors import BusinessRuleViolation, Conflict, NotFound, ValidationFailed
from sh_common.messaging import publish_event
from sh_common.metrics import M

from ..models import Dispense, Drug, DrugInteraction, QueuedPrescription, StockBatch
from ..safety import check_items
from ..schemas import (CheckRequest, DrugIn, DrugOut, InteractionIn, PharmacyStats, QueueOut, StockLevel,
                       StockReceive, VerifyRequest, Warning)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["pharmacy"])
Pharmacist = Annotated[Principal, Depends(require_roles(Role.PHARMACIST))]
Manager = Annotated[Principal, Depends(require_roles(Role.PHARMACIST, Role.ADMIN))]


def _level(d: Drug) -> StockLevel:
    today = date.today()
    live = [b for b in d.batches if b.expiry_date >= today and b.quantity > 0]
    return StockLevel(drug_code=d.code, name=d.name, on_hand=d.on_hand, reorder_level=d.reorder_level,
                      below_reorder=d.on_hand <= d.reorder_level,
                      nearest_expiry=min((b.expiry_date for b in live), default=None))


@router.get("/drugs", response_model=list[DrugOut])
async def formulary(_: Annotated[Principal, Depends(current_principal)], session: SessionDep,
                    q: str | None = Query(default=None, max_length=60)) -> list[DrugOut]:
    stmt = select(Drug)
    if q:
        stmt = stmt.where(or_(func.lower(Drug.name).like(f"%{q.lower()}%"),
                              func.lower(Drug.generic_name).like(f"%{q.lower()}%")))
    return [DrugOut.model_validate(d) for d in (await session.execute(stmt.order_by(Drug.name))).scalars()]


@router.put("/drugs/{code}", response_model=DrugOut)
async def upsert_drug(code: str, body: DrugIn, user: Manager, session: SessionDep) -> DrugOut:
    if code != body.code:
        raise ValidationFailed("Code in path and body differ")
    d = await session.get(Drug, code)
    if d is None:
        d = Drug(**body.model_dump())
        session.add(d)
    else:
        for k, v in body.model_dump().items():
            setattr(d, k, v)
    audit(session, user, "update", "drug", code, purpose="formulary")
    await session.commit()
    await session.refresh(d, ["batches"])
    return DrugOut.model_validate(d)


@router.post("/interactions", status_code=201)
async def add_interaction(body: InteractionIn, user: Manager, session: SessionDep) -> dict:
    a, b = sorted((body.drug_a.lower(), body.drug_b.lower()))
    exists = (await session.execute(select(DrugInteraction).where(DrugInteraction.drug_a == a,
                                                                  DrugInteraction.drug_b == b))).first()
    if exists:
        raise Conflict("Interaction already recorded")
    session.add(DrugInteraction(drug_a=a, drug_b=b, severity=body.severity, description=body.description,
                                source=body.source))
    await session.commit()
    return {"drug_a": a, "drug_b": b}


@router.get("/stock", response_model=list[StockLevel])
async def stock(_: Annotated[Principal, Depends(require_roles(Role.PHARMACIST, Role.ADMIN, Role.NURSE,
                                                              Role.SERVICE))],
                session: SessionDep, low_only: bool = False) -> list[StockLevel]:
    levels = [_level(d) for d in (await session.execute(select(Drug).order_by(Drug.name))).scalars()]
    return [lv for lv in levels if lv.below_reorder] if low_only else levels


@router.post("/stock/receive", response_model=StockLevel, status_code=201)
async def receive_stock(body: StockReceive, user: Pharmacist, session: SessionDep) -> StockLevel:
    d = await session.get(Drug, body.drug_code)
    if d is None:
        raise NotFound("Drug not in formulary")
    if body.expiry_date <= date.today():
        raise ValidationFailed("Batch is already expired")
    session.add(StockBatch(**body.model_dump()))
    audit(session, user, "create", "stock_batch", body.drug_code, purpose="inventory")
    await session.commit()
    await session.refresh(d, ["batches"])
    return _level(d)


@router.post("/pharmacy/check", response_model=list[Warning])
async def safety_check(body: CheckRequest, _: Annotated[Principal, Depends(require_roles(
        Role.PHARMACIST, Role.DOCTOR))], session: SessionDep) -> list[Warning]:
    return [Warning(**w) for w in await check_items(session, [i.model_dump() for i in body.items], body.allergies)]


@router.get("/pharmacy/queue", response_model=list[QueueOut])
async def queue(_: Pharmacist, session: SessionDep, status: str = "pending_verification,verified") -> list[QueueOut]:
    rows = (await session.execute(select(QueuedPrescription).where(QueuedPrescription.status.in_(status.split(",")))
                                  .order_by(QueuedPrescription.received_at))).scalars()
    return [QueueOut.model_validate(r) for r in rows]


async def _queued(session, prescription_id: str) -> QueuedPrescription:
    q = await session.get(QueuedPrescription, prescription_id, with_for_update=True)
    if q is None:
        raise NotFound("Prescription not in the pharmacy queue")
    return q


@router.get("/pharmacy/queue/{prescription_id}", response_model=QueueOut)
async def queue_item(prescription_id: str, user: Pharmacist, session: SessionDep) -> QueueOut:
    q = await _queued(session, prescription_id)
    audit(session, user, "read", "prescription", q.prescription_id, patient_id=q.patient_id, purpose="dispensing")
    await session.commit()
    return QueueOut.model_validate(q)


@router.post("/pharmacy/queue/{prescription_id}/verify", response_model=QueueOut)
async def verify(prescription_id: str, body: VerifyRequest, user: Pharmacist, session: SessionDep) -> QueueOut:
    q = await _queued(session, prescription_id)
    if q.status != "pending_verification":
        raise BusinessRuleViolation(f"Prescription is {q.status}")
    major = [w for w in q.safety_warnings if w["severity"] in ("major", "moderate")]
    if body.decision == "approve" and major and not body.override_reason:
        raise ValidationFailed("Safety warnings are open: approving needs an override reason")
    q.status = "verified" if body.decision == "approve" else "rejected"
    q.verified_by, q.verified_at = user.sub, datetime.now(timezone.utc)
    q.override_reason = body.override_reason
    audit(session, user, "approve" if body.decision == "approve" else "reject", "prescription", q.prescription_id,
          patient_id=q.patient_id, purpose="override" if body.override_reason else "verification")
    log.info("pharmacy.verified", extra={"outcome": q.status, "override": bool(body.override_reason)})
    await session.commit()
    return QueueOut.model_validate(q)


@router.post("/pharmacy/queue/{prescription_id}/dispense", response_model=QueueOut)
async def dispense(prescription_id: str, user: Pharmacist, session: SessionDep) -> QueueOut:
    q = await _queued(session, prescription_id)
    if q.status != "verified":
        raise BusinessRuleViolation("Only verified prescriptions can be dispensed")
    today = date.today()
    billed: list[dict] = []
    for item in q.items:
        drug = await session.get(Drug, item["drug_code"])
        if drug is None:
            raise BusinessRuleViolation(f"{item['drug_code']} is not in the formulary")
        need = int(item["quantity"])
        batches = (await session.execute(select(StockBatch).where(
            StockBatch.drug_code == drug.code, StockBatch.quantity > 0, StockBatch.expiry_date >= today)
            .order_by(StockBatch.expiry_date).with_for_update())).scalars().all()  # first expiry, first out
        if sum(b.quantity for b in batches) < need:
            raise Conflict(f"Insufficient stock for {drug.code}", code="STOCK_INSUFFICIENT")
        for b in batches:
            take = min(b.quantity, need)
            if take == 0:
                break
            b.quantity -= take
            need -= take
            session.add(Dispense(prescription_id=q.prescription_id, drug_code=drug.code, batch_id=b.id,
                                 quantity=take, unit_price=drug.unit_price, dispensed_by=user.sub))
        billed.append({"drug_code": drug.code, "quantity": int(item["quantity"]), "unit_price": drug.unit_price})
        await session.flush()
        await session.refresh(drug, ["batches"])
        if drug.on_hand <= drug.reorder_level:
            publish_event(session, "StockBelowReorderLevel", {"drug_id": drug.code, "drug_code": drug.code,
                                                              "level": drug.on_hand,
                                                              "reorder_level": drug.reorder_level})
            M.pharmacy_stock_low().add(1, {"category": drug.drug_class})
    q.status, q.dispensed_at = "dispensed", datetime.now(timezone.utc)
    publish_event(session, "MedicationDispensed", {"prescription_id": q.prescription_id, "patient_id": q.patient_id,
                                                   "encounter_id": q.encounter_id, "items": billed},
                  patient_id=q.patient_id)
    audit(session, user, "dispense", "prescription", q.prescription_id, patient_id=q.patient_id, purpose="dispensing")
    await session.commit()
    return QueueOut.model_validate(q)


@router.get("/pharmacy/stats", response_model=PharmacyStats)
async def stats(_: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE, Role.PHARMACIST))],
                session: SessionDep) -> PharmacyStats:
    count = lambda st: select(func.count()).select_from(QueuedPrescription).where(QueuedPrescription.status == st)
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    disp = (await session.execute(select(func.count()).select_from(QueuedPrescription).where(
        QueuedPrescription.dispensed_at >= since))).scalar_one()
    low = [lv for lv in [_level(d) for d in (await session.execute(select(Drug))).scalars()] if lv.below_reorder]
    return PharmacyStats(pending_verification=(await session.execute(count("pending_verification"))).scalar_one(),
                         verified_waiting=(await session.execute(count("verified"))).scalar_one(),
                         dispensed_today=disp, low_stock=low)
