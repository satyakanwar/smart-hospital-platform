import pytest
from sqlalchemy import select

from sh_common.contracts import contract_errors
from sh_common.messaging import build_event
from sh_common.models import OutboxMessage
from sh_common.testing import auth

DOC = auth("doctor", sub="u-doc", staff_id="doc-1")
NURSE = auth("nurse", sub="u-nurse")
PID = "pat-1"


async def deliver(state, topic, event_type, data, patient_id=None):
    ev = build_event(event_type, data, patient_id=patient_id, producer="test")
    assert not contract_errors(ev.model_dump(mode="json")), contract_errors(ev.model_dump(mode="json"))
    await state.broker.publish(topic, event_type, ev.event_id, ev.model_dump(mode="json"), ev.correlation_id)
    await state.consumer.drain()
    return ev


@pytest.fixture(scope="module")
async def chart(client, state):
    await deliver(state, "patient-events", "PatientRegistered", {"patient_id": PID, "mrn": "CC100001"}, PID)
    return PID


@pytest.fixture(scope="module")
async def encounter(client, state, chart):
    await deliver(state, "appointment-events", "PatientCheckedIn",
                  {"appointment_id": "appt-1", "patient_id": PID, "doctor_id": "doc-1", "department_code": "GMED",
                   "time": "2026-12-17T09:00:00+00:00"},
                  PID)
    encs = (await client.get("/v1/encounters", params={"patient_id": PID}, headers=DOC)).json()
    assert len(encs) == 1 and encs[0]["appointment_id"] == "appt-1"
    return encs[0]


async def test_unknown_patient_rejected(client):
    r = await client.post("/v1/encounters", json={"patient_id": "nobody"}, headers=DOC)
    assert r.status_code == 404


async def test_nurse_records_vitals_and_note_rules(client, encounter):
    r = await client.post(f"/v1/patients/{PID}/vitals", headers=NURSE,
                          json={"encounter_id": encounter["id"], "pulse_bpm": 88, "spo2": 97, "temperature_c": 37.4})
    assert r.status_code == 201
    assert (await client.post(f"/v1/encounters/{encounter['id']}/notes", headers=NURSE,
                              json={"note_type": "consultation", "content": "x"})).status_code == 403
    assert (await client.post(f"/v1/encounters/{encounter['id']}/notes", headers=NURSE,
                              json={"note_type": "nursing", "content": "Comfortable"})).status_code == 201
    bad = await client.post(f"/v1/patients/{PID}/vitals", headers=NURSE, json={"spo2": 140})
    assert bad.status_code == 422


async def test_note_amendments_keep_history(client, encounter):
    n = (await client.post(f"/v1/encounters/{encounter['id']}/notes", headers=DOC,
                           json={"note_type": "consultation", "content": "Rash on forearm, 3 days."})).json()
    r = await client.put(f"/v1/notes/{n['id']}", headers=DOC,
                         json={"content": "Rash on left forearm, 3 days, itchy.", "reason": "added detail"})
    assert r.status_code == 200 and r.json()["version"] == 2
    assert r.json()["amendments"][0]["previous_content"] == "Rash on forearm, 3 days."
    other = await client.put(f"/v1/notes/{n['id']}", headers=auth("doctor", sub="u-other"),
                             json={"content": "x", "reason": "nope"})
    assert other.status_code == 403


async def test_allergies_visible_to_pharmacist_not_lab(client, chart):
    r = await client.post(f"/v1/patients/{PID}/allergies", headers=DOC,
                          json={"substance": "Penicillin", "severity": "severe", "reaction": "anaphylaxis"})
    assert r.status_code == 201
    assert (await client.get(f"/v1/patients/{PID}/allergies", headers=auth("pharmacist"))).json()[0]["substance"] == "Penicillin"
    assert (await client.get(f"/v1/patients/{PID}/allergies", headers=auth("lab_technician"))).status_code == 403
    assert (await client.get(f"/v1/patients/{PID}/allergies", headers=auth("patient", patient_id="other"))).status_code == 403


async def test_orders_and_prescriptions_publish_events(client, encounter, state):
    o = await client.post(f"/v1/encounters/{encounter['id']}/lab-orders", headers=DOC,
                          json={"tests": ["cbc", "k"], "priority": "urgent"})
    assert o.status_code == 201 and o.json()["tests"] == ["CBC", "K"]
    rx = await client.post(f"/v1/encounters/{encounter['id']}/prescriptions", headers=DOC, json={"items": [
        {"drug_code": "AMOX500", "drug_name": "Amoxicillin 500 mg", "dose_amount": 500, "dose_unit": "mg",
         "frequency_per_day": 3, "duration_days": 5, "quantity": 15}]})
    assert rx.status_code == 201
    async with state.db.sessionmaker() as s:
        types = {r.event_type for r in (await s.execute(select(OutboxMessage))).scalars()}
    assert {"LabOrdered", "PrescriptionIssued"} <= types
    # results and dispensing flow back through events
    await deliver(state, "lab-events", "LabResultReady", {"order_id": o.json()["id"], "result_ref": "r-1", "patient_id": PID,
                                                          "abnormal": True, "critical": False}, PID)
    await deliver(state, "pharmacy-events", "MedicationDispensed", {"prescription_id": rx.json()["id"],
                                                                    "patient_id": PID, "items": []}, PID)
    enc = (await client.get(f"/v1/encounters/{encounter['id']}", headers=DOC)).json()
    assert enc["lab_orders"][0]["status"] == "resulted" and enc["lab_orders"][0]["abnormal"] is True
    assert enc["prescriptions"][0]["status"] == "dispensed"


async def test_patient_summary_only_shows_shared_notes(client, encounter):
    s = await client.post(f"/v1/encounters/{encounter['id']}/summaries", headers=DOC,
                          json={"note_type": "encounter_summary", "content": "Approved summary.",
                                "visible_to_patient": True})
    assert s.status_code == 201 and s.json()["source"] == "ai_approved"
    nurse_try = await client.post(f"/v1/encounters/{encounter['id']}/summaries", headers=NURSE,
                                  json={"note_type": "encounter_summary", "content": "x"})
    assert nurse_try.status_code == 403
    summ = (await client.get(f"/v1/patients/{PID}/summary", headers=auth("patient", patient_id=PID))).json()
    assert [n["content"] for n in summ["shared_notes"]] == ["Approved summary."]
    assert summ["allergies"][0]["substance"] == "Penicillin"


async def test_close_encounter_publishes_billable_services(client, encounter, state):
    r = await client.post(f"/v1/encounters/{encounter['id']}/close", headers=DOC)
    assert r.status_code == 200 and r.json()["status"] == "closed"
    async with state.db.sessionmaker() as s:
        ev = (await s.execute(select(OutboxMessage).where(OutboxMessage.event_type == "EncounterClosed"))).scalar_one()
    assert ev.payload["data"]["services"] == [{"code": "CONSULT_GMED", "quantity": 1}]
    late = await client.post(f"/v1/encounters/{encounter['id']}/notes", headers=DOC,
                             json={"note_type": "progress", "content": "late"})
    assert late.status_code == 422


async def test_admission_opens_ipd_encounter_discharge_closes(client, state, chart):
    await deliver(state, "bed-events", "PatientAdmitted", {"admission_id": "adm-1", "patient_id": PID,
                                                           "bed_id": "b-1", "ward_code": "GW1",
                                                           "admitted_at": "2026-12-15T09:00:00+00:00"}, PID)
    encs = (await client.get("/v1/encounters", params={"patient_id": PID, "status": "open"}, headers=DOC)).json()
    assert any(e["admission_id"] == "adm-1" and e["type"] == "ipd" for e in encs)
    await deliver(state, "bed-events", "PatientDischarged", {"admission_id": "adm-1", "patient_id": PID,
                                                             "bed_id": "b-1", "discharged_at": "2026-12-17T09:00:00+00:00"}, PID)
    encs = (await client.get("/v1/encounters", params={"patient_id": PID, "status": "open"}, headers=DOC)).json()
    assert not any(e["admission_id"] == "adm-1" for e in encs)
