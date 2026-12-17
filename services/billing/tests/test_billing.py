from datetime import datetime, timedelta, timezone

import pytest

from sh_common.contracts import contract_errors
from sh_common.messaging import build_event
from sh_common.testing import auth

import app.api.routes as routes

BO = auth("billing_officer", sub="u-bo")
PID = "pat-1"
TARIFFS = [("CONSULT_GEN", "General consultation", "consultation", 500, True),
           ("CONSULT_DERM", "Dermatology consultation", "consultation", 700, True),
           ("LAB_CBC", "Complete blood count", "lab", 350, True),
           ("LAB_K", "Serum potassium", "lab", 250, True),
           ("BED_GENERAL", "General ward bed-day", "bed", 2500, True),
           ("BED_PRIVATE", "Private room bed-day", "bed", 6000, False)]


class FakePatients:
    async def get(self, path, **kw):
        return {"id": PID, "mrn": "CC100001", "first_name": "Asha", "last_name": "Verma",
                "insurance_provider": "SafeCare Health", "insurance_number": "SC-1001"}


@pytest.fixture(autouse=True)
def _patients(monkeypatch):
    monkeypatch.setattr(routes, "patient_client", lambda: FakePatients())


@pytest.fixture(scope="module", autouse=True)
async def tariffs(client):
    for code, desc, cat, amount, covered in TARIFFS:
        r = await client.put(f"/v1/tariffs/{code}", headers=auth("admin"), json={
            "code": code, "description": desc, "category": cat, "amount": amount, "insurance_covered": covered})
        assert r.status_code == 200


async def deliver(state, topic, event_type, data, dup=False):
    ev = build_event(event_type, data, patient_id=data.get("patient_id"), producer="test")
    assert not contract_errors(ev.model_dump(mode="json")), contract_errors(ev.model_dump(mode="json"))
    await state.broker.publish(topic, event_type, ev.event_id, ev.model_dump(mode="json"), ev.correlation_id)
    if dup:  # at-least-once delivery: the same event arrives twice
        await state.broker.publish_raw(topic, "billing-service", ev.event_id + "-again", event_type,
                                       ev.model_dump_json())
    await state.consumer.drain()


async def test_opd_visit_charges_invoice_and_payment(client, state):
    await deliver(state, "emr-events", "EncounterClosed", {"encounter_id": "enc-1", "patient_id": PID, "type": "opd",
                                                           "services": [{"code": "CONSULT_DERM", "quantity": 1}]},
                  dup=True)
    await deliver(state, "lab-events", "LabResultReady", {"order_id": "o1", "patient_id": PID, "result_ref": "o1",
                                                          "abnormal": False, "encounter_id": "enc-1", "tests": ["CBC"]})
    await deliver(state, "pharmacy-events", "MedicationDispensed", {
        "prescription_id": "rx1", "patient_id": PID, "encounter_id": "enc-1",
        "items": [{"drug_code": "AMOX500", "quantity": 15, "unit_price": 6.5}]})
    open_charges = (await client.get("/v1/charges", params={"patient_id": PID}, headers=BO)).json()
    assert len(open_charges) == 3, "duplicate EncounterClosed must not create a second consultation charge"
    inv = await client.post("/v1/invoices", headers=BO, json={"patient_id": PID, "encounter_id": "enc-1"})
    assert inv.status_code == 201, inv.text
    body = inv.json()
    assert body["subtotal"] == 700 + 350 + 97.5 and body["total"] == body["subtotal"]
    assert body["invoice_number"].startswith("INV-")
    pdf = await client.get(f"/v1/invoices/{body['id']}/pdf", headers=BO)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    again = await client.post("/v1/invoices", headers=BO, json={"patient_id": PID, "encounter_id": "enc-1"})
    assert again.status_code == 422 and again.json()["error"]["code"] == "NO_CHARGES"
    over = await client.post(f"/v1/invoices/{body['id']}/payments", headers=BO, json={"amount": 99999,
                                                                                    "method": "cash"})
    assert over.status_code == 422
    paid = await client.post(f"/v1/invoices/{body['id']}/payments", headers=BO, json={"amount": body["total"],
                                                                                    "method": "upi"})
    assert paid.json()["status"] == "paid" and paid.json()["balance"] == 0
    # patients see their own invoices only
    assert (await client.get(f"/v1/invoices/{body['id']}", headers=auth("patient", patient_id=PID))).status_code == 200
    assert (await client.get(f"/v1/invoices/{body['id']}", headers=auth("patient", patient_id="x"))).status_code == 403


async def test_discharge_saga_generates_ipd_invoice_and_t7_precheck(client, state):
    admitted = datetime.now(timezone.utc) - timedelta(days=2, hours=3)
    await deliver(state, "bed-events", "PatientAdmitted", {"admission_id": "adm-1", "patient_id": PID, "bed_id": "b1", "ward_code": "GW1",
                                                           "ward_type": "general", "admitted_at": admitted.isoformat()})
    await deliver(state, "lab-events", "LabResultReady", {"order_id": "o2", "patient_id": PID, "tests": ["K"], "result_ref": "o2", "abnormal": True})
    await deliver(state, "bed-events", "PatientDischarged", {"admission_id": "adm-1", "patient_id": PID, "bed_id": "b1",
                                                             "discharged_at": datetime.now(timezone.utc).isoformat()})
    invs = (await client.get("/v1/invoices", params={"patient_id": PID}, headers=BO)).json()
    ipd = next(i for i in invs if i["type"] == "ipd")
    bed = next(line for line in ipd["lines"] if line["category"] == "bed")
    assert bed["quantity"] == 3 and ipd["total"] == 3 * 2500 + 250
    pre = await client.post("/v1/claims/precheck", headers=BO, json={"invoice_id": ipd["id"],
                                                                    "documents": ["invoice", "id_proof"]})
    assert pre.status_code == 201
    missing = {f["document"] for f in pre.json()["findings"] if f["code"] == "MISSING_DOCUMENT"}
    assert missing == {"discharge_summary", "insurance_card", "admission_note", "lab_reports"}
    assert pre.json()["ready"] is False
    blocked = await client.post(f"/v1/claims/{pre.json()['id']}/submit", headers=BO)
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "CLAIM_NOT_READY"
    full = await client.post("/v1/claims/precheck", headers=BO, json={"invoice_id": ipd["id"], "documents": [
        "invoice", "id_proof", "discharge_summary", "insurance_card", "admission_note", "lab_reports"]})
    assert full.json()["ready"] is True
    sub = await client.post(f"/v1/claims/{full.json()['id']}/submit", headers=BO)
    assert sub.json()["status"] == "submitted" and sub.json()["insurer_reference"].startswith("MOCK-")


async def test_cancelled_admission_voids_charges(client, state):
    await deliver(state, "bed-events", "PatientAdmitted", {"admission_id": "adm-2", "patient_id": "pat-2", "bed_id": "b2", "ward_code": "GW1",
                                                           "ward_type": "general",
                                                           "admitted_at": datetime.now(timezone.utc).isoformat()})
    await deliver(state, "lab-events", "LabResultReady", {"order_id": "o3", "patient_id": "pat-2", "tests": ["K"], "result_ref": "o3", "abnormal": False})
    await deliver(state, "bed-events", "PatientDischarged", {"admission_id": "adm-2", "patient_id": "pat-2", "bed_id": "b2",
                                                             "cancelled": True,
                                                             "discharged_at": datetime.now(timezone.utc).isoformat()})
    assert (await client.get("/v1/charges", params={"patient_id": "pat-2"}, headers=BO)).json() == []
    assert len((await client.get("/v1/charges", params={"patient_id": "pat-2", "status": "void"},
                                 headers=BO)).json()) == 1


async def test_stats_and_roles(client):
    assert (await client.get("/v1/billing/stats", headers=auth("admin"))).json()["invoices_today"] >= 2
    assert (await client.post("/v1/invoices", headers=auth("doctor"), json={"patient_id": PID})).status_code == 403
