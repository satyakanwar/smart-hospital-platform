"""Charges are collected from other services' events (saga: admission -> discharge -> invoice)."""
from __future__ import annotations

import logging
import math
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from sh_common.db import new_id
from sh_common.messaging import EventEnvelope

from .models import AdmissionStay, Charge, PatientAccount, Tariff

log = logging.getLogger(__name__)


async def _tariff(session: AsyncSession, code: str, fallback: str | None = None) -> Tariff | None:
    t = await session.get(Tariff, code)
    if t is None and fallback:
        t = await session.get(Tariff, fallback)
    return t


async def _charge(session: AsyncSession, source_ref: str, patient_id: str, category: str, code: str,
                  description: str, quantity: float, unit_price: float, covered: bool = True,
                  encounter_id: str | None = None, admission_id: str | None = None) -> None:
    # ON CONFLICT on source_ref makes every charge line idempotent.
    await session.execute(insert(Charge).values(
        id=new_id(),
        patient_id=patient_id, encounter_id=encounter_id, admission_id=admission_id, source_ref=source_ref,
        category=category, code=code, description=description, quantity=quantity, unit_price=unit_price,
        amount=round(quantity * unit_price, 2), insurance_covered=covered, status="open",
    ).on_conflict_do_nothing(index_elements=["source_ref"]))


async def _open_admission(session: AsyncSession, patient_id: str) -> str | None:
    stay = (await session.execute(select(AdmissionStay).where(AdmissionStay.patient_id == patient_id,
                                                              AdmissionStay.discharged_at.is_(None)))).scalars().first()
    return stay.admission_id if stay else None


async def on_registered(session: AsyncSession, e: EventEnvelope) -> None:
    if await session.get(PatientAccount, e.data["patient_id"]) is None:
        session.add(PatientAccount(patient_id=e.data["patient_id"], mrn=e.data.get("mrn")))


async def on_encounter_closed(session: AsyncSession, e: EventEnvelope) -> None:
    for i, svc in enumerate(e.data.get("services", [])):
        t = await _tariff(session, svc["code"], "CONSULT_GEN")
        if t is None:
            log.error("billing.tariff_missing", extra={"code": svc["code"], "error_code": "CONFIG_ERROR"})
            raise RuntimeError(f"No tariff for {svc['code']}")
        await _charge(session, f"{e.event_id}:{i}", e.data["patient_id"], t.category, t.code, t.description,
                      svc.get("quantity", 1), t.amount, t.insurance_covered, encounter_id=e.data["encounter_id"],
                      admission_id=await _open_admission(session, e.data["patient_id"]))


async def on_lab_result(session: AsyncSession, e: EventEnvelope) -> None:
    for code in e.data.get("tests", []):
        t = await _tariff(session, f"LAB_{code}")
        if t is None:
            raise RuntimeError(f"No tariff for LAB_{code}")
        await _charge(session, f"{e.event_id}:{code}", e.data["patient_id"], "lab", t.code, t.description, 1,
                      t.amount, t.insurance_covered, encounter_id=e.data.get("encounter_id"),
                      admission_id=await _open_admission(session, e.data["patient_id"]))


async def on_dispensed(session: AsyncSession, e: EventEnvelope) -> None:
    for item in e.data.get("items", []):
        await _charge(session, f"{e.event_id}:{item['drug_code']}", e.data["patient_id"], "pharmacy",
                      f"PHARM_{item['drug_code']}", f"Medicine {item['drug_code']}", item["quantity"],
                      item["unit_price"], True, encounter_id=e.data.get("encounter_id"),
                      admission_id=await _open_admission(session, e.data["patient_id"]))


async def on_admitted(session: AsyncSession, e: EventEnvelope) -> None:
    if await session.get(AdmissionStay, e.data["admission_id"]) is None:
        session.add(AdmissionStay(admission_id=e.data["admission_id"], patient_id=e.data["patient_id"],
                                  ward_type=e.data.get("ward_type", "general"),
                                  admitted_at=datetime.fromisoformat(e.data["admitted_at"])))


async def on_discharged(session: AsyncSession, e: EventEnvelope) -> None:
    from .api.routes import build_invoice

    stay = await session.get(AdmissionStay, e.data["admission_id"], with_for_update=True)
    if stay is None or stay.discharged_at is not None:
        return
    stay.discharged_at = datetime.fromisoformat(e.data["discharged_at"])
    if e.data.get("cancelled"):
        # Compensation: a cancelled admission releases its accrued charges.
        for c in (await session.execute(select(Charge).where(Charge.admission_id == stay.admission_id,
                                                             Charge.status == "open"))).scalars():
            c.status = "void"
        return
    days = max(1, math.ceil((stay.discharged_at - stay.admitted_at).total_seconds() / 86400))
    t = await _tariff(session, f"BED_{stay.ward_type.upper()}", "BED_GENERAL")
    if t is None:
        raise RuntimeError("No bed tariff configured")
    await _charge(session, f"{e.event_id}:bed", stay.patient_id, "bed", t.code, t.description, days, t.amount,
                  t.insurance_covered, admission_id=stay.admission_id)
    await session.flush()
    await build_invoice(session, stay.patient_id, admission_id=stay.admission_id)


HANDLERS = {"PatientRegistered": on_registered, "EncounterClosed": on_encounter_closed,
            "LabResultReady": on_lab_result, "MedicationDispensed": on_dispensed,
            "PatientAdmitted": on_admitted, "PatientDischarged": on_discharged}
