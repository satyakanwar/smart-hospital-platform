"""EMR reactions to other services' facts."""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sh_common.messaging import EventEnvelope

from .models import Encounter, LabOrder, PatientChart, Prescription


async def on_patient_registered(session: AsyncSession, e: EventEnvelope) -> None:
    if await session.get(PatientChart, e.data["patient_id"]) is None:
        session.add(PatientChart(patient_id=e.data["patient_id"], mrn=e.data.get("mrn")))


async def on_checked_in(session: AsyncSession, e: EventEnvelope) -> None:
    """PatientCheckedIn opens the outpatient encounter for the doctor."""
    exists = (await session.execute(select(Encounter).where(
        Encounter.appointment_id == e.data["appointment_id"]))).scalar_one_or_none()
    if exists is None:
        session.add(Encounter(patient_id=e.data["patient_id"], appointment_id=e.data["appointment_id"],
                              doctor_id=e.data.get("doctor_id"), department_code=e.data.get("department_code"),
                              type="opd"))


async def on_lab_result(session: AsyncSession, e: EventEnvelope) -> None:
    order = await session.get(LabOrder, e.data["order_id"], with_for_update=True)
    if order is None:
        return
    order.status, order.result_ref = "resulted", e.data.get("result_ref")
    order.abnormal = e.data.get("abnormal")
    order.critical = order.critical or bool(e.data.get("critical"))
    order.resulted_at = datetime.now(timezone.utc)


async def on_critical(session: AsyncSession, e: EventEnvelope) -> None:
    order = await session.get(LabOrder, e.data["order_id"], with_for_update=True)
    if order is not None:
        order.critical = True


async def on_dispensed(session: AsyncSession, e: EventEnvelope) -> None:
    rx = await session.get(Prescription, e.data["prescription_id"], with_for_update=True)
    if rx is not None:
        rx.status, rx.dispensed_at = "dispensed", datetime.now(timezone.utc)


async def on_admitted(session: AsyncSession, e: EventEnvelope) -> None:
    exists = (await session.execute(select(Encounter).where(
        Encounter.admission_id == e.data["admission_id"]))).scalar_one_or_none()
    if exists is None:
        session.add(Encounter(patient_id=e.data["patient_id"], admission_id=e.data["admission_id"],
                              doctor_id=e.data.get("attending_doctor_id"), type="ipd",
                              department_code=e.data.get("ward_code")))


async def on_discharged(session: AsyncSession, e: EventEnvelope) -> None:
    enc = (await session.execute(select(Encounter).where(
        Encounter.admission_id == e.data["admission_id"]).with_for_update())).scalar_one_or_none()
    if enc is not None and enc.status == "open":
        enc.status, enc.closed_at = "closed", datetime.now(timezone.utc)


HANDLERS = {"PatientRegistered": on_patient_registered, "PatientCheckedIn": on_checked_in,
            "LabResultReady": on_lab_result, "CriticalLabValueDetected": on_critical,
            "MedicationDispensed": on_dispensed, "PatientAdmitted": on_admitted,
            "PatientDischarged": on_discharged}
