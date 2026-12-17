import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from sh_common.errors import NotFound
from sh_common.messaging import build_event
from sh_common.models import OutboxMessage
from sh_common.testing import auth

import app.api.routes as routes

SLOTS: dict[str, dict] = {}


def make_slot(hours_ahead: int = 24, status: str = "free") -> dict:
    start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=hours_ahead)
    sid = str(uuid.uuid4())
    SLOTS[sid] = {"id": sid, "doctor_id": "doc-1", "doctor_name": "Dr Kavya Rao", "department_id": "dep-1",
                  "department_code": "DERM", "department_name": "Dermatology", "start_at": start.isoformat(),
                  "end_at": (start + timedelta(minutes=15)).isoformat(), "status": status}
    return SLOTS[sid]


class FakeStaff:
    """Test double for the Doctor and Staff service's GET /v1/slots/{id}."""

    async def get(self, path, **kw):
        sid = path.rsplit("/", 1)[-1]
        if sid not in SLOTS:
            raise NotFound("Slot not found")
        return SLOTS[sid]


@pytest.fixture(autouse=True)
def _staff(monkeypatch):
    monkeypatch.setattr(routes, "staff_client", lambda: FakeStaff())


def patient(pid: str) -> dict:
    return auth("patient", patient_id=pid)


async def test_t1_twenty_parallel_bookings_exactly_one_wins(client):
    slot = make_slot()

    async def attempt(i):
        return await client.post("/v1/appointments", json={"slot_id": slot["id"]}, headers=patient(f"p-{i}"))

    results = await asyncio.gather(*[attempt(i) for i in range(20)])
    codes = sorted(r.status_code for r in results)
    assert codes.count(201) == 1 and codes.count(409) == 19, codes
    assert all(r.json()["error"]["code"] == "SLOT_TAKEN" for r in results if r.status_code == 409)


async def test_booking_publishes_event_and_patient_scope(client, state):
    slot = make_slot(30)
    r = await client.post("/v1/appointments", json={"slot_id": slot["id"], "channel": "agent"},
                          headers=patient("p-100"))
    assert r.status_code == 201 and r.json()["channel"] == "agent"
    appt = r.json()
    async with state.db.sessionmaker() as s:
        ev = (await s.execute(select(OutboxMessage).where(OutboxMessage.event_type == "AppointmentBooked"))).scalars().all()
    assert any(e.payload["data"]["appointment_id"] == appt["id"] for e in ev)
    assert (await client.get(f"/v1/appointments/{appt['id']}", headers=patient("p-100"))).status_code == 200
    assert (await client.get(f"/v1/appointments/{appt['id']}", headers=patient("p-999"))).status_code == 403
    mine = (await client.get("/v1/appointments", headers=patient("p-100"))).json()
    assert mine["total"] == 1


async def test_receptionist_needs_patient_id_and_blocked_slot_rejected(client):
    slot = make_slot(40)
    r = await client.post("/v1/appointments", json={"slot_id": slot["id"]}, headers=auth("receptionist"))
    assert r.status_code == 422
    blocked = make_slot(41, status="blocked")
    r = await client.post("/v1/appointments", json={"slot_id": blocked["id"], "patient_id": "p-5"},
                          headers=auth("receptionist"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "SLOT_UNAVAILABLE"
    past = make_slot(-2)
    r = await client.post("/v1/appointments", json={"slot_id": past["id"], "patient_id": "p-5"},
                          headers=auth("receptionist"))
    assert r.status_code == 422


async def test_cancel_frees_slot_and_offers_waitlist(client):
    slot = make_slot(50)
    w = await client.post("/v1/waitlist", json={"department_code": "derm"}, headers=patient("p-wait"))
    assert w.status_code == 201
    booked = (await client.post("/v1/appointments", json={"slot_id": slot["id"]}, headers=patient("p-201"))).json()
    c = await client.post(f"/v1/appointments/{booked['id']}/cancel", json={"reason": "travel"},
                          headers=patient("p-201"))
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    offers = (await client.get("/v1/waitlist", headers=patient("p-wait"))).json()
    assert offers[0]["status"] == "offered" and offers[0]["offered_slot_id"] == slot["id"]
    accepted = await client.post(f"/v1/waitlist/{offers[0]['id']}/accept", headers=patient("p-wait"))
    assert accepted.status_code == 201 and accepted.json()["slot_id"] == slot["id"]


async def test_reschedule(client):
    a = make_slot(60)
    b = make_slot(61)
    appt = (await client.post("/v1/appointments", json={"slot_id": a["id"]}, headers=patient("p-300"))).json()
    r = await client.put(f"/v1/appointments/{appt['id']}/reschedule", json={"new_slot_id": b["id"]},
                         headers=patient("p-300"))
    assert r.status_code == 200 and r.json()["slot_id"] == b["id"]
    # the freed slot can now be booked by someone else
    r = await client.post("/v1/appointments", json={"slot_id": a["id"]}, headers=patient("p-301"))
    assert r.status_code == 201


async def test_checkin_consultation_flow_and_stats(client):
    slot = make_slot(1)
    appt = (await client.post("/v1/appointments", json={"slot_id": slot["id"], "patient_id": "p-400"},
                              headers=auth("receptionist"))).json()
    assert (await client.post(f"/v1/appointments/{appt['id']}/start", headers=auth("doctor"))).status_code == 422
    ci = await client.post(f"/v1/appointments/{appt['id']}/checkin", headers=auth("receptionist"))
    assert ci.status_code == 200 and ci.json()["checked_in_at"]
    assert (await client.post(f"/v1/appointments/{appt['id']}/start", headers=auth("doctor"))).status_code == 200
    assert (await client.post(f"/v1/appointments/{appt['id']}/complete", headers=auth("doctor"))).json()["status"] == "completed"
    stats = (await client.get("/v1/appointments/stats", params={"date": slot["start_at"][:10]},
                              headers=auth("admin"))).json()
    assert stats["total"] >= 1


async def test_slot_blocked_event_cancels_booking(client, state):
    slot = make_slot(70)
    appt = (await client.post("/v1/appointments", json={"slot_id": slot["id"]}, headers=patient("p-500"))).json()
    ev = build_event("SlotBlocked", {"slot_id": slot["id"], "doctor_id": "doc-1", "appointment_id": appt["id"]},
                     producer="staff-service")
    await state.broker.publish("staff-events", "SlotBlocked", ev.event_id, ev.model_dump(mode="json"),
                               ev.correlation_id)
    await state.consumer.drain()
    r = await client.get(f"/v1/appointments/{appt['id']}", headers=patient("p-500"))
    assert r.json()["status"] == "cancelled" and r.json()["cancelled_reason"] == "doctor unavailable"
