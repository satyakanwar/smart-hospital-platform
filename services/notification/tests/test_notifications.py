from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from sh_common.errors import DependencyUnavailable
from sh_common.contracts import contract_errors
from sh_common.messaging import build_event
from sh_common.testing import auth

from app.delivery import SkipSend, dispatch_due
from app.models import MockDelivery, Notification


class OkResolver:
    async def address(self, n):
        if n.recipient_ref == "no-consent":
            raise SkipSend("patient has not consented to communications")
        return "+910000000000" if n.channel == "sms" else "someone@citycare.example"


class DownResolver:
    async def address(self, n):
        raise DependencyUnavailable("patient-service unavailable")


async def deliver(state, topic, event_type, data, event=None):
    ev = event or build_event(event_type, data, patient_id=data.get("patient_id"), producer="test")
    assert not contract_errors(ev.model_dump(mode="json")), contract_errors(ev.model_dump(mode="json"))
    await state.broker.publish(topic, event_type, ev.event_id, ev.model_dump(mode="json"), ev.correlation_id)
    await state.consumer.drain()
    return ev


def booked(appt="appt-1", hours=30, patient="pat-1"):
    return {"appointment_id": appt, "patient_id": patient, "doctor_id": "doc-1", "doctor_name": "Dr Kavya Rao",
            "department_code": "DERM", "slot_id": "s1",
            "slot": (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(), "channel": "portal"}


async def rows(state, **where):
    async with state.db.sessionmaker() as s:
        stmt = select(Notification)
        for k, v in where.items():
            stmt = stmt.where(getattr(Notification, k) == v)
        return (await s.execute(stmt)).scalars().all()


async def test_booking_schedules_confirmation_and_two_reminders(client, state):
    ev = await deliver(state, "appointment-events", "AppointmentBooked", booked())
    n = await rows(state, appointment_id="appt-1")
    assert sorted(x.template_code for x in n) == ["APPT_CONFIRMED", "APPT_REMINDER_24H", "APPT_REMINDER_2H"]
    # T3-style: the same event redelivered (e.g. after a restart) creates nothing new
    await deliver(state, "appointment-events", "AppointmentBooked", None, event=ev)
    await state.broker.publish_raw("appointment-events", "notification-service", ev.event_id + "-x",
                                   "AppointmentBooked", ev.model_dump_json())
    await state.consumer.drain()
    assert len(await rows(state, appointment_id="appt-1")) == 3


async def test_dispatch_sends_due_once(client, state):
    sent = await dispatch_due(state.db.sessionmaker, OkResolver())
    assert sent >= 1
    again = await dispatch_due(state.db.sessionmaker, OkResolver())
    async with state.db.sessionmaker() as s:
        deliveries = (await s.execute(select(MockDelivery))).scalars().all()
    confirm = [d for d in deliveries if "confirmed" in d.body]
    assert len(confirm) == 1 and "Dr Kavya Rao" in confirm[0].body
    assert again == 0


async def test_cancel_removes_pending_reminders(client, state):
    await deliver(state, "appointment-events", "AppointmentCancelled", {**booked(), "reason": "travel"})
    n = {x.template_code: x.status for x in await rows(state, appointment_id="appt-1")}
    assert n["APPT_REMINDER_24H"] == "cancelled" and n["APPT_REMINDER_2H"] == "cancelled"
    assert n["APPT_CANCELLED"] == "scheduled"


async def test_reminders_inside_the_window_are_skipped(client, state):
    await deliver(state, "appointment-events", "AppointmentBooked", booked("appt-2", hours=1))
    assert sorted(x.template_code for x in await rows(state, appointment_id="appt-2")) == ["APPT_CONFIRMED"]


async def test_critical_lab_is_urgent_to_doctor(client, state):
    await deliver(state, "lab-events", "CriticalLabValueDetected", {
        "alert_id": "a1", "order_id": "ord-12345678", "result_id": "r1", "patient_id": "pat-1", "test": "K",
        "flag": "critical_high", "ordering_doctor_id": "doc-1"})
    n = (await rows(state, template_code="CRITICAL_LAB_DOCTOR"))[0]
    assert n.priority == "urgent" and n.recipient_kind == "doctor"


async def test_retry_then_fail_records_failed_work(client, state, monkeypatch):
    await deliver(state, "billing-events", "InvoiceGenerated", {"invoice_id": "i1", "invoice_number": "INV-5001",
                                                                "patient_id": "pat-9", "type": "opd",
                                                                "amount": 1147.5})
    monkeypatch.setattr("app.delivery.settings.max_attempts", 2)
    for _ in range(2):
        async with state.db.sessionmaker() as s, s.begin():
            await s.execute(update(Notification).where(Notification.template_code == "INVOICE_READY")
                            .values(scheduled_for=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await dispatch_due(state.db.sessionmaker, DownResolver())
    n = (await rows(state, template_code="INVOICE_READY"))[0]
    assert n.status == "failed" and n.attempts == 2
    r = await client.post(f"/v1/notifications/{n.id}/retry", headers=auth("admin"))
    assert r.json()["status"] == "scheduled"


async def test_no_consent_is_skipped(client, state):
    await deliver(state, "bed-events", "PatientDischarged", {"admission_id": "adm-1", "patient_id": "no-consent",
                                                             "bed_id": "b1", "discharged_at": "2026-12-17T09:00:00+00:00"})
    await deliver(state, "bed-events", "PatientDischarged", {"admission_id": "adm-1", "patient_id": "no-consent",
                                                             "bed_id": "b1", "discharged_at": "2026-12-17T09:00:00+00:00"})
    await dispatch_due(state.db.sessionmaker, OkResolver())
    statuses = {x.status for x in await rows(state, patient_id="no-consent")}
    assert statuses == {"skipped"}


async def test_patient_sees_own_notifications_only(client):
    mine = (await client.get("/v1/notifications", headers=auth("patient", patient_id="pat-1"))).json()
    assert mine and all(n["patient_id"] == "pat-1" for n in mine)
    assert (await client.get("/v1/notifications/stats", headers=auth("doctor"))).status_code == 403
