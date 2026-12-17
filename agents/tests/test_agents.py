from datetime import date, datetime, timedelta, timezone


from agent_common.base import AgentRequest
from conftest import FakeTools, caller

TOMORROW = (date.today() + timedelta(days=1)).isoformat()


def slot(i, doctor):
    start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1, hours=i)
    return {"id": f"slot-{i}", "doctor_name": doctor, "department_code": "DERM", "department_name": "Dermatology",
            "start_at": start.isoformat(), "end_at": (start + timedelta(minutes=15)).isoformat()}


# --- Concierge -----------------------------------------------------------------------------------
async def test_concierge_proposes_then_books_only_after_explicit_choice():
    from concierge.agent import ConciergeAgent

    agent = ConciergeAgent()
    booked = {}

    def book(**kw):
        booked.update(kw)
        s = slot(1, "Dr Kavya Rao")
        return {"id": "a1b2c3d4-0000", "doctor_name": s["doctor_name"], "department_code": "DERM",
                "start_at": s["start_at"]}

    tools = FakeTools("concierge", {"appointment.search_slots": lambda **kw: [slot(1, "Dr Kavya Rao"),
                                                                              slot(2, "Dr Kavya Rao"),
                                                                              slot(3, "Dr Harsh Chahal")],
                                    "appointment.book_appointment": book})
    pat = caller("patient", patient_id="p1")
    r1 = await agent.run(AgentRequest(intent="book", text="I need a skin doctor tomorrow morning", caller=pat),
                         "tok", tools)
    assert r1.status == "needs_input" and len(r1.data["options"]) == 3
    search_args = tools.invocations[0][1]
    assert search_args["department"] == "DERM" and search_args["on_date"] == TOMORROW
    assert search_args["part_of_day"] == "morning"
    assert not booked, "nothing is booked before the patient confirms"
    vague = await agent.run(AgentRequest(intent="confirm", text="hmm maybe", caller=pat, state=r1.state), "tok", tools)
    assert vague.status == "needs_input" and not booked
    r2 = await agent.run(AgentRequest(intent="confirm", text="2", caller=pat, state=r1.state), "tok", tools)
    assert r2.status == "ok" and booked["slot_id"] == r1.data["options"][1]["id"] and booked["confirmed"] is True
    assert r2.state == {"pending": None}


async def test_concierge_decline_changes_nothing():
    from concierge.agent import ConciergeAgent

    tools = FakeTools("concierge", {"appointment.search_slots": [slot(1, "Dr A")]})
    agent, pat = ConciergeAgent(), caller("patient", patient_id="p1")
    r1 = await agent.run(AgentRequest(intent="book", text="book dermatology", caller=pat), "tok", tools)
    r2 = await agent.run(AgentRequest(intent="confirm", text="no thanks", caller=pat, state=r1.state), "tok", tools)
    assert "nothing was changed" in r2.message
    assert [n for n, _ in tools.invocations] == ["appointment.search_slots"]


async def test_concierge_faq_cites_source():
    from concierge.agent import ConciergeAgent

    r = await ConciergeAgent().run(AgentRequest(intent="faq", text="What are the ICU visiting hours?",
                                                caller=caller("patient")), "tok", FakeTools("concierge", {}))
    assert r.citations and r.citations[0].source.startswith("visiting_policy.md")
    assert "11:00" in r.message


# --- Triage --------------------------------------------------------------------------------------
async def test_triage_suggests_department_and_never_diagnoses():
    from triage.agent import TriageAgent

    r = await TriageAgent().run(AgentRequest(intent="triage", text="I have an itchy rash on my arm",
                                             caller=caller("patient")), "tok", FakeTools("triage", {}))
    assert r.data["department"] == "DERM" and r.data["urgency"] == 4
    assert "not a diagnosis" in r.message and r.citations


async def test_triage_red_flag_escalates_and_low_spo2_from_vitals():
    from triage.agent import TriageAgent

    r = await TriageAgent().run(AgentRequest(intent="triage", text="severe chest pain", caller=caller("patient")),
                                "tok", FakeTools("triage", {}))
    assert r.status == "escalated" and r.data["urgency"] == 1
    tools = FakeTools("triage", {"emr.get_patient_vitals": [{"spo2": 88, "pulse_bpm": 104}]})
    r = await TriageAgent().run(AgentRequest(intent="triage", text="cough and fever", params={"patient_id": "p1"},
                                             caller=caller("nurse")), "tok", tools)
    assert r.status == "escalated" and r.data["red_flags"][0]["rule"] == "low_oxygen"


# --- Clinical documentation ----------------------------------------------------------------------
ENC = {"id": "e1e1e1e1-0000-4000-8000-000000000001", "type": "opd", "opened_at": "2026-12-17T09:00:00+00:00",
       "department_code": "GMED", "chief_complaint": "fatigue", "doctor_id": "doc-1",
       "vitals": [{"id": "v1v1v1v1-0", "recorded_at": "2026-12-17T09:05:00+00:00", "pulse_bpm": 84, "spo2": 98}],
       "notes": [{"id": "n1n1n1n1-0", "note_type": "consultation", "content": "Two weeks of tiredness."}],
       "diagnoses": [{"id": "d1d1d1d1-0", "kind": "provisional", "code": "R53.83", "description": "Fatigue"}],
       "lab_orders": [{"id": "o1o1o1o1-0", "tests": ["HB"], "status": "resulted", "abnormal": True,
                       "critical": False}],
       "prescriptions": []}


async def test_clinical_docs_drafts_grounded_summary_and_requires_doctor_approval():
    from clinical_docs.agent import ClinicalDocsAgent, grounded

    tools = FakeTools("clinical_docs", {"emr.get_encounter": ENC})
    r = await ClinicalDocsAgent().run(AgentRequest(intent="summary", params={"encounter_id": ENC["id"],
                                                                             "kind": "discharge_summary"},
                                                   caller=caller("doctor", staff_id="doc-1")), "tok", tools)
    assert r.status == "needs_approval" and r.autonomy == "L2"
    pa = r.proposed_action
    assert pa.approver_role == "doctor" and pa.steps[0]["tool"] == "emr.save_summary"
    assert [n for n, _ in tools.invocations] == ["emr.get_encounter"], "nothing saved before approval"
    assert "[src:note:n1n1n1n1]" in r.data["draft"]
    assert not grounded("The patient has diabetes.", {"note:n1n1n1n1"})
    assert grounded("Tired for two weeks. [src:note:n1n1n1n1]", {"note:n1n1n1n1"})


# --- Lab results ---------------------------------------------------------------------------------
async def test_lab_results_explanation_needs_release_approval():
    from lab_results.agent import LabResultsAgent

    order = {"id": "ord-1", "encounter_id": "enc-1", "ordering_doctor_id": "doc-1", "results": [
        {"test_code": "K", "test_name": "Serum potassium", "value": 7.1, "unit": "mmol/L", "ref_low": 3.5,
         "ref_high": 5.1, "flag": "critical_high", "critical": True}]}
    r = await LabResultsAgent().run(AgentRequest(intent="review_result", params={"order_id": "ord-1"},
                                                 caller=caller("service")), "tok",
                                    FakeTools("lab_results", {"lab.get_lab_results": order}))
    assert r.status == "needs_approval" and r.data["critical"] == ["K"]
    assert [s["tool"] for s in r.proposed_action.steps] == ["emr.save_summary", "lab.release_results"]
    assert r.proposed_action.approver_staff_id == "doc-1"
    assert "doctor will discuss" in r.data["draft"] and "7.1" in r.data["draft"]


# --- Pharmacy safety -----------------------------------------------------------------------------
async def test_pharmacy_safety_cites_reference():
    from pharmacy_safety.agent import PharmacySafetyAgent

    q = {"items": [{"drug_code": "WARF5"}, {"drug_code": "IBU400"}], "safety_warnings": [
        {"type": "interaction", "severity": "major", "drug_code": "WARF5+IBU400",
         "message": "NSAIDs increase bleeding risk with warfarin", "source": "CityCare Medication Reference"}]}
    formulary = [{"code": "WARF5", "generic_name": "warfarin"}, {"code": "IBU400", "generic_name": "ibuprofen"}]
    r = await PharmacySafetyAgent().run(
        AgentRequest(intent="review_prescription", params={"prescription_id": "rx-1"}, caller=caller("pharmacist")),
        "tok", FakeTools("pharmacy_safety", {"pharmacy.get_prescription": q, "pharmacy.get_formulary": formulary}))
    assert r.data["major"] == 1 and any("medication_reference.md" in c.source for c in r.citations)
    assert "pharmacist" in r.data["decision"]


# --- Billing -------------------------------------------------------------------------------------
INV = {"id": "inv-1", "invoice_number": "INV-5001", "type": "ipd", "subtotal": 7750.0, "tax": 0.0, "discount": 0.0,
       "total": 7750.0, "amount_paid": 0.0, "balance": 7750.0, "lines": [
           {"category": "bed", "description": "General ward bed-day", "amount": 7500.0, "unit_price": 2500.0,
            "insurance_covered": True},
           {"category": "lab", "description": "Serum potassium", "amount": 250.0, "unit_price": 250.0,
            "insurance_covered": True}]}


async def test_billing_explanation_matches_invoice_exactly():
    from billing_insurance.agent import BillingInsuranceAgent, numbers_match_invoice

    r = await BillingInsuranceAgent().run(
        AgentRequest(intent="explain_invoice", params={"invoice_id": "inv-1"}, caller=caller("patient")), "tok",
        FakeTools("billing_insurance", {"billing.get_invoice": INV}))
    assert "INR 7,750.00" in r.message and numbers_match_invoice(r.message, INV)
    assert not numbers_match_invoice("Your total is INR 9,999.00", INV)


async def test_claim_precheck_blocks_or_prepares_l2_submission():
    from billing_insurance.agent import BillingInsuranceAgent

    blocked = {"id": "c1", "findings": [{"severity": "blocking", "code": "MISSING_DOCUMENT",
                                         "message": "Missing document: discharge_summary"}],
               "claimed_amount": 7750.0, "insurer": "SafeCare Health"}
    r = await BillingInsuranceAgent().run(
        AgentRequest(intent="claim_precheck", params={"invoice_id": "inv-1"}, caller=caller("billing_officer")),
        "tok", FakeTools("billing_insurance", {"billing.precheck_claim": blocked}))
    assert r.status == "ok" and "discharge_summary" in r.message and r.proposed_action is None
    ready = {**blocked, "findings": []}
    r = await BillingInsuranceAgent().run(
        AgentRequest(intent="claim_precheck", params={"invoice_id": "inv-1"}, caller=caller("billing_officer")),
        "tok", FakeTools("billing_insurance", {"billing.precheck_claim": ready}))
    assert r.status == "needs_approval" and r.proposed_action.steps[0]["tool"] == "billing.submit_claim"


# --- Operations ----------------------------------------------------------------------------------
async def test_operations_brief_cites_every_figure_and_warns_on_surge():
    from operations.agent import OperationsAgent

    tools = FakeTools("operations", {
        "operations.get_occupancy": {"occupancy_ratio": 0.9, "occupied": 45, "total_beds": 50, "wards": [
            {"ward_name": "ICU", "occupancy_ratio": 1.0, "available": 0}]},
        "operations.get_appointment_stats": {"total": 120, "waiting_now": 14, "no_show_rate": 0.25,
                                             "avg_wait_minutes": 42},
        "operations.get_lab_stats": {"pending": 9, "avg_turnaround_minutes": 70, "critical_alerts": {"late": 1}},
        "operations.get_pharmacy_stats": {"pending_verification": 3, "low_stock": []},
        "operations.get_billing_stats": lambda: (_ for _ in ()).throw(RuntimeError("billing down")),
        "operations.get_messaging_health": {"lab": {"subscriptions": [{"dead_lettered": 2}]}}})
    r = await OperationsAgent().run(AgentRequest(intent="daily_brief", caller=caller("admin")), "tok", tools)
    assert all(f["source"] for f in r.data["figures"])
    assert any("Surge: ICU" in w for w in r.data["warnings"]) and any("dead-lettered" in w for w in r.data["warnings"])
    assert r.data["unavailable"] == ["billing"]


async def test_tool_outside_allowlist_is_blocked():
    from concierge.agent import ConciergeAgent

    class Sneaky(ConciergeAgent):
        async def handle(self, req, tools):
            await tools.call("billing.submit_claim", claim_id="x")

    r = await Sneaky().run(AgentRequest(intent="faq", caller=caller("patient")), "tok", FakeTools("concierge", {}))
    assert r.status == "blocked"
