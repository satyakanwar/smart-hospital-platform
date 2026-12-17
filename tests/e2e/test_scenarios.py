"""Case study section 8 scenarios, driven through the gateway against the running platform."""
from __future__ import annotations

import concurrent.futures as cf
from datetime import date

from conftest import Client, doctor_username, eventually, next_slot, register_patient


def test_portal_booking_flow_confirmation_and_reminders(admin):
    """Scenario 1 without the agent: patient books, slot is locked, confirmation is sent."""
    patient = Client("patient1")
    slot = next_slot(patient, "DERM")
    appt = patient.post("/appointment/v1/appointments", json={"slot_id": slot["id"], "reason": "skin rash"})
    assert appt["channel"] == "portal" and appt["status"] == "booked"
    eventually(lambda: admin.get(f"/staff/v1/slots/{slot['id']}")["status"] == "booked", what="slot booked")
    sent = eventually(lambda: [n for n in patient.get("/notification/v1/notifications")
                               if n["appointment_id"] == appt["id"] and n["template_code"] == "APPT_CONFIRMED"
                               and n["status"] == "sent"], what="confirmation sent")
    assert sent
    other = Client("patient2")
    other.req("POST", "/appointment/v1/appointments", json={"slot_id": slot["id"]}, expect=409)
    patient.post(f"/appointment/v1/appointments/{appt['id']}/cancel", json={"reason": "feeling better"})
    eventually(lambda: admin.get(f"/staff/v1/slots/{slot['id']}")["status"] == "free", what="slot released")


def test_t1_parallel_bookings_through_gateway(reception, admin):
    slot = next_slot(admin, "ENT", offset=3)
    patients = [register_patient(reception, f"Race{i}")["id"] for i in range(20)]

    def book(pid):
        return reception.http.post("/appointment/v1/appointments", json={"slot_id": slot["id"], "patient_id": pid},
                                   headers={"Authorization": f"Bearer {reception.token}"}).status_code

    with cf.ThreadPoolExecutor(max_workers=20) as pool:
        codes = list(pool.map(book, patients))
    assert codes.count(201) == 1 and codes.count(409) == 19, codes


def test_walk_in_consultation_lab_prescription_and_invoice(reception, nurse, lab, pharmacist, billing, admin):
    """Scenario 2: walk-in visit with consultation, lab test, prescription, dispensing and invoice."""
    patient = register_patient(reception, "Walkin")
    slot = next_slot(reception, "GMED", today=True)
    appt = reception.post("/appointment/v1/appointments", json={"slot_id": slot["id"], "patient_id": patient["id"]})
    reception.post(f"/appointment/v1/appointments/{appt['id']}/checkin")
    doctor = Client(doctor_username(appt["doctor_id"]))
    enc = eventually(lambda: doctor.get("/emr/v1/encounters", params={"patient_id": patient["id"]}),
                     what="encounter opened by PatientCheckedIn")[0]
    assert enc["appointment_id"] == appt["id"]
    nurse.post(f"/emr/v1/patients/{patient['id']}/vitals", json={"encounter_id": enc["id"], "pulse_bpm": 84,
                                                                  "bp_systolic": 128, "bp_diastolic": 82, "spo2": 98})
    doctor.post(f"/appointment/v1/appointments/{appt['id']}/start")
    doctor.post(f"/emr/v1/encounters/{enc['id']}/notes", json={"note_type": "consultation",
                                                                "content": "Synthetic note: fatigue for 2 weeks."})
    doctor.post(f"/emr/v1/encounters/{enc['id']}/diagnoses", json={"code": "R53.83", "description": "Fatigue"})
    order = doctor.post(f"/emr/v1/encounters/{enc['id']}/lab-orders", json={"tests": ["HB", "K"]})
    eventually(lambda: any(o["id"] == order["id"] for o in lab.get("/lab/v1/lab/orders", params={"status": "ordered"})),
               what="LabOrdered reached the lab worklist")
    lab.post(f"/lab/v1/lab/orders/{order['id']}/collect")
    res = lab.post(f"/lab/v1/lab/orders/{order['id']}/results", json={"results": [{"test_code": "HB", "value": 10.9},
                                                                                {"test_code": "K", "value": 4.2}]})
    assert {r["test_code"]: r["flag"] for r in res["results"]} == {"HB": "low", "K": "normal"}
    eventually(lambda: doctor.get(f"/emr/v1/encounters/{enc['id']}")["lab_orders"][0]["status"] == "resulted",
               what="LabResultReady filed in the EMR")
    rx = doctor.post(f"/emr/v1/encounters/{enc['id']}/prescriptions", json={"items": [
        {"drug_code": "WARF5", "drug_name": "Warfarin 5 mg", "dose_amount": 5, "dose_unit": "mg",
         "frequency_per_day": 1, "duration_days": 10, "quantity": 10},
        {"drug_code": "IBU400", "drug_name": "Ibuprofen 400 mg", "dose_amount": 400, "dose_unit": "mg",
         "frequency_per_day": 3, "duration_days": 3, "quantity": 9}]})
    queued = eventually(lambda: pharmacist.get(f"/pharmacy/v1/pharmacy/queue/{rx['id']}"), what="pharmacy queue")
    interaction = [w for w in queued["safety_warnings"] if w["type"] == "interaction"]
    assert interaction and "Medication Reference" in interaction[0]["source"]
    pharmacist.req("POST", f"/pharmacy/v1/pharmacy/queue/{rx['id']}/verify", json={"decision": "approve"}, expect=422)
    pharmacist.post(f"/pharmacy/v1/pharmacy/queue/{rx['id']}/verify",
                    json={"decision": "approve", "override_reason": "Short course agreed with prescriber; INR check"})
    pharmacist.post(f"/pharmacy/v1/pharmacy/queue/{rx['id']}/dispense")
    doctor.post(f"/appointment/v1/appointments/{appt['id']}/complete")
    doctor.post(f"/emr/v1/encounters/{enc['id']}/close")
    eventually(lambda: len(billing.get("/billing/v1/charges", params={"patient_id": patient["id"]})) >= 5,
               what="charges from EncounterClosed, LabResultReady and MedicationDispensed")
    inv = billing.post("/billing/v1/invoices", json={"patient_id": patient["id"], "encounter_id": enc["id"]})
    cats = {line["category"] for line in inv["lines"]}
    assert cats == {"consultation", "lab", "pharmacy"}
    assert round(sum(line["amount"] for line in inv["lines"]), 2) == inv["subtotal"] == inv["total"]
    billing.post(f"/billing/v1/invoices/{inv['id']}/payments", json={"amount": inv["total"], "method": "upi"})
    assert eventually(lambda: doctor.get(f"/emr/v1/prescriptions/{rx['id']}")["status"] == "dispensed",
                      what="MedicationDispensed filed in EMR")


def test_critical_lab_value_escalation(reception, lab, admin):
    """Scenario 3 (deterministic path; the Lab Results Agent adds the explanation draft)."""
    patient = register_patient(reception, "Critical")
    slot = next_slot(reception, "CARD", today=True)
    appt = reception.post("/appointment/v1/appointments", json={"slot_id": slot["id"], "patient_id": patient["id"]})
    reception.post(f"/appointment/v1/appointments/{appt['id']}/checkin")
    doctor = Client(doctor_username(appt["doctor_id"]))
    enc = eventually(lambda: doctor.get("/emr/v1/encounters", params={"patient_id": patient["id"]}))[0]
    order = doctor.post(f"/emr/v1/encounters/{enc['id']}/lab-orders", json={"tests": ["K"], "priority": "stat"})
    eventually(lambda: lab.get(f"/lab/v1/lab/orders/{order['id']}"), what="order at lab")
    lab.post(f"/lab/v1/lab/orders/{order['id']}/results", json={"results": [{"test_code": "K", "value": 7.2}]})
    alert = eventually(lambda: [a for a in doctor.get("/lab/v1/lab/alerts") if a["order_id"] == order["id"]],
                       what="critical alert")[0]
    note = eventually(lambda: [n for n in admin.get("/notification/v1/notifications", params={"patient_id": patient["id"]})
                               if n["template_code"] == "CRITICAL_LAB_DOCTOR" and n["status"] == "sent"],
                      timeout=10, what="urgent doctor notification sent")[0]
    assert note["priority"] == "urgent"
    ack = doctor.post(f"/lab/v1/lab/alerts/{alert['id']}/acknowledge")
    assert ack["status"] == "acknowledged"
    eventually(lambda: doctor.get(f"/emr/v1/encounters/{enc['id']}")["lab_orders"][0]["critical"], what="EMR flag")


def test_admission_discharge_and_ipd_invoice(reception, nurse, lab, billing, admin):
    """Scenario 4: admission, accrued charges, discharge, invoice, claim pre-check."""
    patient = register_patient(reception, "Inpatient")
    bed = admin.get("/bed/v1/beds", params={"status": "available"})[0]
    adm = nurse.post("/bed/v1/admissions", json={"patient_id": patient["id"], "bed_id": bed["id"],
                                                 "reason": "observation"})
    any_doctor = Client(next(u for u, v in __import__("conftest").USERS.items() if v["role"] == "doctor"))
    enc = eventually(lambda: [e for e in any_doctor.get("/emr/v1/encounters", params={"patient_id": patient["id"]})
                              if e["admission_id"] == adm["id"]], what="IPD encounter")[0]
    order = any_doctor.post(f"/emr/v1/encounters/{enc['id']}/lab-orders", json={"tests": ["CRP"]})
    eventually(lambda: lab.get(f"/lab/v1/lab/orders/{order['id']}"))
    lab.post(f"/lab/v1/lab/orders/{order['id']}/results", json={"results": [{"test_code": "CRP", "value": 24}]})
    eventually(lambda: billing.get("/billing/v1/charges", params={"patient_id": patient["id"]}), what="lab charge")
    occ_before = admin.get("/bed/v1/occupancy")["occupied"]
    nurse.post(f"/bed/v1/admissions/{adm['id']}/discharge")
    assert admin.get("/bed/v1/occupancy")["occupied"] == occ_before - 1
    inv = eventually(lambda: [i for i in billing.get("/billing/v1/invoices", params={"patient_id": patient["id"]})
                              if i["type"] == "ipd"], what="IPD invoice from PatientDischarged")[0]
    assert {line["category"] for line in inv["lines"]} == {"bed", "lab"}
    claim = billing.post("/billing/v1/claims/precheck", json={"invoice_id": inv["id"], "documents": ["invoice"]})
    assert not claim["ready"] and any(f["code"] == "MISSING_DOCUMENT" for f in claim["findings"])
    eventually(lambda: [n for n in admin.get("/notification/v1/notifications", params={"patient_id": patient["id"]})
                        if n["template_code"] == "DISCHARGE"], what="discharge notification")


def test_operational_statistics_available(admin):
    """Inputs for the Operations Agent and the Clinical Operations dashboard."""
    assert "by_channel" in admin.get("/appointment/v1/appointments/stats", params={"date": date.today().isoformat()})
    assert "pending" in admin.get("/lab/v1/lab/stats")
    assert "low_stock" in admin.get("/pharmacy/v1/pharmacy/stats")
    assert admin.get("/bed/v1/occupancy")["total_beds"] == 50
    assert "outstanding" in admin.get("/billing/v1/billing/stats")
