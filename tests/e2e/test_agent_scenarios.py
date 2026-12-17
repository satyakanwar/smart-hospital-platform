"""Agent scenarios through the gateway: Concierge booking (scenario 1), critical value explanation with
doctor approval (scenario 3), discharge summary approval (scenario 4), triage, pharmacy advisory,
billing explanation and the operations brief (scenario 5)."""
from __future__ import annotations

from conftest import Client, USERS, doctor_username, eventually, next_slot, register_patient


def chat(client: Client, message: str, conversation_id: str | None = None) -> dict:
    body = {"message": message}
    if conversation_id:
        body["conversation_id"] = conversation_id
    return client.post("/agents/v1/chat", json=body)


def test_scenario1_concierge_books_after_confirmation(admin):
    patient = Client("patient4")
    r1 = chat(patient, "I need a skin doctor tomorrow morning")
    assert r1["agent"] == "concierge" and r1["status"] == "needs_input", r1
    options = r1["data"]["options"]
    assert options and all(o["department_code"] == "DERM" for o in options)
    before = patient.get("/appointment/v1/appointments")["total"]
    r2 = chat(patient, "2", r1["conversation_id"])
    assert r2["status"] == "ok" and "Booked" in r2["message"], r2
    assert patient.get("/appointment/v1/appointments")["total"] == before + 1
    appts = patient.get("/appointment/v1/appointments", params={"upcoming": True, "status": "booked",
                                                                  "limit": 100})["items"]
    new = next(a for a in appts if a["slot_id"] == options[1]["id"])
    assert new["channel"] == "agent"
    eventually(lambda: admin.get(f"/staff/v1/slots/{new['slot_id']}")["status"] == "booked")
    stats = admin.get("/appointment/v1/appointments/stats", params={"date": new["start_at"][:10]})
    assert stats["by_channel"].get("agent", 0) >= 1


def test_concierge_faq_with_citation():
    r = chat(Client("patient5"), "What are the visiting hours for the ICU?")
    assert r["citations"] and r["citations"][0]["source"].startswith("visiting_policy.md")


def test_triage_red_flag_escalates_to_nurse(nurse):
    r = chat(Client("patient6"), "my mother suddenly has slurred speech and her face is drooping")
    assert r["status"] == "escalated" and "108" in r["message"]
    esc = nurse.get("/agents/v1/escalations")
    assert any("stroke" in e["rules"] for e in esc)


def test_triage_suggestion_for_nurse(reception, nurse):
    patient = register_patient(reception, "Triage")
    r = nurse.post("/agents/v1/agents/triage/run", json={"intent": "triage", "text": "itchy rash for a week",
                                                         "params": {"patient_id": patient["id"]}})
    assert r["status"] == "ok" and r["data"]["department"] == "DERM" and "not a diagnosis" in r["message"]


def test_scenario3_critical_value_explanation_released_after_doctor_approval(reception, lab):
    patient = register_patient(reception, "Explain")
    slot = next_slot(reception, "GMED", today=True)
    appt = reception.post("/appointment/v1/appointments", json={"slot_id": slot["id"], "patient_id": patient["id"]})
    reception.post(f"/appointment/v1/appointments/{appt['id']}/checkin")
    doctor = Client(doctor_username(appt["doctor_id"]))
    enc = eventually(lambda: doctor.get("/emr/v1/encounters", params={"patient_id": patient["id"]}))[0]
    order = doctor.post(f"/emr/v1/encounters/{enc['id']}/lab-orders", json={"tests": ["K", "HB"]})
    eventually(lambda: lab.get(f"/lab/v1/lab/orders/{order['id']}"))
    lab.post(f"/lab/v1/lab/orders/{order['id']}/results", json={"results": [{"test_code": "K", "value": 6.9},
                                                                           {"test_code": "HB", "value": 13.1}]})
    approval = eventually(lambda: [a for a in doctor.get("/agents/v1/approvals")
                                   if a["kind"] == "result_explanation" and order["id"][:8] in a["summary"]],
                          timeout=30, what="Lab Results Agent draft in the doctor's inbox")[0]
    assert "doctor will discuss" in approval["draft"]
    decided = doctor.post(f"/agents/v1/approvals/{approval['id']}/decide",
                          json={"decision": "approve", "edited_content": approval["draft"] +
                                "\nPlease attend the review booked for you."})
    assert decided["status"] == "approved" and decided["outcome"]["executed"], decided
    released = doctor.get(f"/lab/v1/lab/orders/{order['id']}")
    assert released["released_to_patient"] is True
    summary = doctor.get(f"/emr/v1/encounters/{enc['id']}")
    note = next(n for n in summary["notes"] if n["note_type"] == "result_explanation")
    assert note["source"] == "ai_approved" and note["visible_to_patient"] and "review booked" in note["content"]


def test_scenario4_discharge_summary_drafted_then_approved(reception, nurse):
    patient = register_patient(reception, "Discharge")
    bed = nurse.get("/bed/v1/beds", params={"status": "available"})[0]
    adm = nurse.post("/bed/v1/admissions", json={"patient_id": patient["id"], "bed_id": bed["id"]})
    any_doc = next(u for u, v in USERS.items() if v["role"] == "doctor")
    doctor = Client(any_doc)
    enc = eventually(lambda: [e for e in doctor.get("/emr/v1/encounters", params={"patient_id": patient["id"]})
                              if e["admission_id"] == adm["id"]])[0]
    doctor.post(f"/emr/v1/encounters/{enc['id']}/notes", json={"note_type": "progress",
                                                                "content": "Observed overnight; stable."})
    r = doctor.post("/agents/v1/agents/clinical_docs/run", json={"intent": "summary", "params": {
        "encounter_id": enc["id"], "kind": "discharge_summary"}})
    assert r["status"] == "needs_approval" and r["approval_id"]
    before = len(doctor.get(f"/emr/v1/encounters/{enc['id']}")["notes"])
    d = doctor.post(f"/agents/v1/approvals/{r['approval_id']}/decide", json={"decision": "approve"})
    assert d["outcome"]["executed"]
    notes = doctor.get(f"/emr/v1/encounters/{enc['id']}")["notes"]
    assert len(notes) == before + 1 and notes[-1]["note_type"] == "discharge_summary"
    nurse.post(f"/bed/v1/admissions/{adm['id']}/discharge")


def test_pharmacy_advisory_and_on_demand_review(reception, pharmacist):
    patient = register_patient(reception, "Pharm")
    slot = next_slot(reception, "CARD", today=True)
    appt = reception.post("/appointment/v1/appointments", json={"slot_id": slot["id"], "patient_id": patient["id"]})
    reception.post(f"/appointment/v1/appointments/{appt['id']}/checkin")
    doctor = Client(doctor_username(appt["doctor_id"]))
    enc = eventually(lambda: doctor.get("/emr/v1/encounters", params={"patient_id": patient["id"]}))[0]
    rx = doctor.post(f"/emr/v1/encounters/{enc['id']}/prescriptions", json={"items": [
        {"drug_code": "ATOR20", "drug_name": "Atorvastatin 20 mg", "dose_amount": 20, "dose_unit": "mg",
         "frequency_per_day": 1, "duration_days": 30, "quantity": 30},
        {"drug_code": "CLAR500", "drug_name": "Clarithromycin 500 mg", "dose_amount": 500, "dose_unit": "mg",
         "frequency_per_day": 2, "duration_days": 7, "quantity": 14}]})
    adv = eventually(lambda: pharmacist.get("/agents/v1/advisories", params={"subject": f"prescription:{rx['id']}"}),
                     timeout=30, what="event-driven pharmacy advisory")
    assert any("medication_reference.md" in c["source"] for c in adv[0]["citations"])
    eventually(lambda: pharmacist.get(f"/pharmacy/v1/pharmacy/queue/{rx['id']}"))
    review = pharmacist.post("/agents/v1/agents/pharmacy_safety/run", json={
        "intent": "review_prescription", "params": {"prescription_id": rx["id"]}})
    assert review["data"]["major"] >= 1 and "myopathy" in str(review["citations"]).lower()


def test_billing_agent_explains_own_invoice_only(reception, billing):
    patient = Client("patient7")
    invoices = billing.get("/billing/v1/invoices")
    if invoices:
        mine = chat(patient, "Can you explain my bill?")
        assert mine["agent"] == "billing_insurance"
        other = invoices[0]["id"]
        r = chat(patient, f"explain invoice {other}")
        if other not in [i["id"] for i in patient.get("/billing/v1/invoices")]:
            assert r["status"] == "blocked"


def test_scenario5_operations_brief_cites_sources(admin):
    r = admin.post("/agents/v1/agents/operations/run", json={"intent": "daily_brief"})
    assert r["status"] == "ok" and "Operations brief" in r["message"]
    figures = r["data"]["figures"]
    assert len(figures) >= 8 and all(f["source"].startswith("operations.") for f in figures)
    stats = admin.get("/agents/v1/agent-stats")
    assert {"concierge", "operations"} <= set(stats["agents"])
