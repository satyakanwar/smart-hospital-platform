from datetime import date, timedelta

import pytest

from sh_common.messaging import build_event
from sh_common.testing import auth

ADMIN = auth("admin")


@pytest.fixture(scope="module")
async def doctor(client):
    d = await client.post("/v1/departments", headers=ADMIN, json={"code": "DERM", "name": "Dermatology"})
    assert d.status_code == 201, d.text
    doc = await client.post("/v1/staff", headers=ADMIN, json={
        "kind": "doctor", "first_name": "Kavya", "last_name": "Rao", "department_id": d.json()["id"],
        "specialty": "Dermatology", "consultation_fee": 600})
    assert doc.status_code == 201, doc.text
    sched = [{"weekday": wd, "start_time": "09:00", "end_time": "12:00", "slot_minutes": 30} for wd in range(7)]
    r = await client.put(f"/v1/doctors/{doc.json()['id']}/schedule", headers=ADMIN, json=sched)
    assert r.status_code == 200 and len(r.json()) == 7
    return doc.json()


async def test_public_department_list(client, doctor):
    r = await client.get("/v1/departments")
    assert r.status_code == 200 and r.json()[0]["code"] == "DERM"


async def test_generate_is_idempotent(client, doctor):
    tomorrow = date.today() + timedelta(days=1)
    r1 = await client.post("/v1/slots/generate", headers=ADMIN, json={"from_date": tomorrow.isoformat(), "days": 3})
    assert r1.json()["created"] == 18  # 6 x 30-minute slots per day
    r2 = await client.post("/v1/slots/generate", headers=ADMIN, json={"from_date": tomorrow.isoformat(), "days": 3})
    assert r2.json()["created"] == 0


async def test_search_slots_by_department_date_and_morning(client, doctor):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    r = await client.get("/v1/slots", params={"department": "derm", "date": tomorrow, "part_of_day": "morning"},
                         headers=auth("patient", patient_id="p1"))
    assert r.status_code == 200 and len(r.json()) == 6
    assert r.json()[0]["doctor_name"] == "Dr Kavya Rao"
    r = await client.get("/v1/slots", params={"department": "derm", "date": tomorrow, "part_of_day": "evening"},
                         headers=auth("patient", patient_id="p1"))
    assert r.json() == []


async def test_only_admin_manages_schedule(client, doctor):
    r = await client.put(f"/v1/doctors/{doctor['id']}/schedule", headers=auth("doctor"), json=[])
    assert r.status_code == 403


async def test_doctor_blocks_only_own_slot(client, doctor):
    slots = (await client.get("/v1/slots", params={"doctor_id": doctor["id"]}, headers=ADMIN)).json()
    other = await client.post(f"/v1/slots/{slots[-1]['id']}/block", json={"reason": "conference"},
                              headers=auth("doctor", staff_id="another-doctor"))
    assert other.status_code == 403
    own = await client.post(f"/v1/slots/{slots[-1]['id']}/block", json={"reason": "conference"},
                            headers=auth("doctor", staff_id=doctor["id"]))
    assert own.status_code == 200 and own.json()["status"] == "blocked"


async def test_booking_events_update_slot_status(client, doctor, state):
    slots = (await client.get("/v1/slots", params={"doctor_id": doctor["id"]}, headers=ADMIN)).json()
    slot = slots[0]
    data = {"appointment_id": "a-1", "slot_id": slot["id"], "doctor_id": doctor["id"], "patient_id": "p-1",
            "slot": slot["start_at"], "department_code": "DERM", "channel": "portal"}
    booked = build_event("AppointmentBooked", data, producer="appointment-service")
    await state.broker.publish("appointment-events", "AppointmentBooked", booked.event_id,
                               booked.model_dump(mode="json"), booked.correlation_id)
    # duplicate delivery of the same event must not change the outcome
    await state.broker.publish_raw("appointment-events", "staff-service", booked.event_id + "-dup",
                                   "AppointmentBooked", booked.model_dump_json())
    await state.consumer.drain()
    r = await client.get(f"/v1/slots/{slot['id']}", headers=ADMIN)
    assert r.json()["status"] == "booked" and r.json()["appointment_id"] == "a-1"
    cancelled = build_event("AppointmentCancelled", data, producer="appointment-service")
    await state.broker.publish("appointment-events", "AppointmentCancelled", cancelled.event_id,
                               cancelled.model_dump(mode="json"), cancelled.correlation_id)
    await state.consumer.drain()
    assert (await client.get(f"/v1/slots/{slot['id']}", headers=ADMIN)).json()["status"] == "free"


async def test_malformed_event_is_dead_lettered(state):
    await state.broker.publish_raw("appointment-events", "staff-service", "bad-1", "AppointmentBooked", "{not json")
    await state.consumer.drain()
    dead = await state.broker.list_dead_letters("staff-service")
    assert any(d["message_id"] == "bad-1" and d["dead_letter_reason"] == "EVENT_INVALID" for d in dead)
