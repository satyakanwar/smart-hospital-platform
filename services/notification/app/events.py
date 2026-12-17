"""Turn domain events into scheduled notifications. The unique dedupe_key makes each one exactly-once."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from sh_common.db import new_id
from sh_common.messaging import EventEnvelope

from .config import settings
from .delivery import dispatch_due
from .models import Notification

log = logging.getLogger(__name__)
TZ = ZoneInfo(settings.hospital_timezone)


async def schedule(session: AsyncSession, *, key: str, kind: str, ref: str, template: str, channel: str = "sms",
                   when: datetime | None = None, context: dict | None = None, patient_id: str | None = None,
                   appointment_id: str | None = None, priority: str = "normal") -> None:
    await session.execute(insert(Notification).values(
        id=new_id(), dedupe_key=key, recipient_kind=kind, recipient_ref=ref,
        patient_id=patient_id, appointment_id=appointment_id, channel=channel, template_code=template,
        context=context or {}, priority=priority, status="scheduled", attempts=0,
        scheduled_for=when or datetime.now(timezone.utc), created_at=datetime.now(timezone.utc),
    ).on_conflict_do_nothing(index_elements=["dedupe_key"]))


def _appt_ctx(d: dict) -> dict:
    start = datetime.fromisoformat(d["slot"]).astimezone(TZ)
    return {"doctor_name": d.get("doctor_name", "your doctor"), "department": d.get("department_code", ""),
            "when": start.strftime("%a %d %b, %I:%M %p"), "time": start.strftime("%I:%M %p"),
            "ref": d["appointment_id"][:8].upper()}


async def _reminders(session: AsyncSession, e: EventEnvelope) -> None:
    d = e.data
    start = datetime.fromisoformat(d["slot"])
    now = datetime.now(timezone.utc)
    for label, delta in (("24H", timedelta(hours=24)), ("2H", timedelta(hours=2))):
        at = start - delta
        if at > now:
            await schedule(session, key=f"{d['appointment_id']}:{d['slot']}:reminder:{label}", kind="patient",
                           ref=d["patient_id"], template=f"APPT_REMINDER_{label}", when=at, context=_appt_ctx(d),
                           patient_id=d["patient_id"], appointment_id=d["appointment_id"])


async def _cancel_pending(session: AsyncSession, appointment_id: str) -> None:
    await session.execute(update(Notification).where(
        Notification.appointment_id == appointment_id, Notification.status.in_(("scheduled", "retrying")),
        Notification.template_code.like("APPT_REMINDER_%")).values(status="cancelled"))


async def on_booked(session: AsyncSession, e: EventEnvelope) -> None:
    d = e.data
    await schedule(session, key=f"{e.event_id}:confirm", kind="patient", ref=d["patient_id"],
                   template="APPT_CONFIRMED", context=_appt_ctx(d), patient_id=d["patient_id"],
                   appointment_id=d["appointment_id"])
    await _reminders(session, e)


async def on_rescheduled(session: AsyncSession, e: EventEnvelope) -> None:
    await _cancel_pending(session, e.data["appointment_id"])
    await schedule(session, key=f"{e.event_id}:resched", kind="patient", ref=e.data["patient_id"],
                   template="APPT_RESCHEDULED", context=_appt_ctx(e.data), patient_id=e.data["patient_id"],
                   appointment_id=e.data["appointment_id"])
    await _reminders(session, e)


async def on_cancelled(session: AsyncSession, e: EventEnvelope) -> None:
    await _cancel_pending(session, e.data["appointment_id"])
    await schedule(session, key=f"{e.event_id}:cancel", kind="patient", ref=e.data["patient_id"],
                   template="APPT_CANCELLED", context={**_appt_ctx(e.data), "reason": e.data.get("reason", "")},
                   patient_id=e.data["patient_id"], appointment_id=e.data["appointment_id"])


async def on_critical(session: AsyncSession, e: EventEnvelope) -> None:
    d = e.data
    await schedule(session, key=f"{e.event_id}:critical", kind="doctor", ref=d["ordering_doctor_id"],
                   template="CRITICAL_LAB_DOCTOR", priority="urgent", patient_id=d["patient_id"],
                   context={"test": d["test"], "flag": d["flag"].replace("_", " "), "order": d["order_id"][:8]})


async def on_lab_ready(session: AsyncSession, e: EventEnvelope) -> None:
    await schedule(session, key=f"{e.event_id}:labready", kind="patient", ref=e.data["patient_id"],
                   template="LAB_READY_PATIENT", patient_id=e.data["patient_id"])


async def on_stock_low(session: AsyncSession, e: EventEnvelope) -> None:
    await schedule(session, key=f"{e.event_id}:stock", kind="role", ref="pharmacist", channel="email",
                   template="STOCK_LOW", context={"drug": e.data["drug_code"], "level": e.data["level"],
                                                  "reorder_level": e.data["reorder_level"]})


async def on_invoice(session: AsyncSession, e: EventEnvelope) -> None:
    await schedule(session, key=f"{e.event_id}:invoice", kind="patient", ref=e.data["patient_id"], channel="email",
                   template="INVOICE_READY", patient_id=e.data["patient_id"],
                   context={"invoice_number": e.data["invoice_number"], "amount": f"{e.data['amount']:,.2f}"})


async def on_discharged(session: AsyncSession, e: EventEnvelope) -> None:
    if e.data.get("cancelled"):
        return
    await schedule(session, key=f"{e.event_id}:discharge", kind="patient", ref=e.data["patient_id"],
                   template="DISCHARGE", patient_id=e.data["patient_id"])


async def on_approval_requested(session: AsyncSession, e: EventEnvelope) -> None:
    await schedule(session, key=f"{e.event_id}:approval", kind="role", ref=e.data["role"], channel="email",
                   template="APPROVAL_REQUESTED", context={"agent": e.data["agent"], "kind": e.data["kind"]})


HANDLERS = {"AppointmentBooked": on_booked, "AppointmentRescheduled": on_rescheduled,
            "AppointmentCancelled": on_cancelled, "CriticalLabValueDetected": on_critical,
            "LabResultReady": on_lab_ready, "StockBelowReorderLevel": on_stock_low, "InvoiceGenerated": on_invoice,
            "PatientDischarged": on_discharged, "ApprovalRequested": on_approval_requested}


async def dispatcher(app: FastAPI, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            n = await dispatch_due(app.state.db.sessionmaker)
        except Exception:
            log.exception("notification.dispatch_error")
            n = 0
        if n == 0:
            try:
                await asyncio.wait_for(stop.wait(), timeout=settings.dispatch_interval_s)
            except asyncio.TimeoutError:
                pass
