"""Curated MCP tools per domain. Tools call the business-service APIs with the CALLER'S token taken from
the MCP request, so each service applies its own role and patient-scope checks. Agents never touch a
database and never receive data the user could not see."""
from __future__ import annotations

import os
from datetime import date
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from sh_common.errors import AppError
from sh_common.http_client import ServiceClient

URLS = {k: os.environ.get(f"{k.upper()}_URL", f"http://localhost:{p}") for k, p in {
    "patient": 8002, "staff": 8003, "appointment": 8004, "emr": 8005, "lab": 8006, "pharmacy": 8007,
    "billing": 8008, "bed": 8009, "notification": 8010}.items()}


def _token(ctx: Context) -> str:
    authz = (ctx.headers or {}).get("authorization", "")
    if not authz.lower().startswith("bearer "):
        raise ToolError("AUTH_INVALID: tool calls require the caller's bearer token")
    return authz.split(" ", 1)[1]


async def _call(ctx: Context, service: str, method: str, path: str, **kw) -> Any:
    client = ServiceClient(f"{service}-service", URLS[service])
    try:
        return await client.request(method, path, token=_token(ctx), **kw)
    except AppError as exc:  # surface the platform error code to the agent (never data)
        raise ToolError(f"{exc.code}: {exc.message}") from exc


# --- appointment ---------------------------------------------------------------------------------
appointment = MCPServer("appointment-mcp", instructions="Search, book, reschedule and cancel appointments.")


@appointment.tool()
async def list_departments(ctx: Context) -> list[dict]:
    """List hospital departments with codes (for example DERM for dermatology)."""
    return await _call(ctx, "staff", "GET", "/v1/departments")


@appointment.tool()
async def search_slots(department: str, ctx: Context, on_date: str | None = None, part_of_day: str | None = None,
                       limit: int = 5) -> list[dict]:
    """Free appointment slots for a department code on a date (YYYY-MM-DD); part_of_day is morning, afternoon or evening."""
    params = {"department": department, "limit": min(limit, 20)}
    if on_date:
        params["date"] = date.fromisoformat(on_date).isoformat()
    if part_of_day:
        params["part_of_day"] = part_of_day
    rows = await _call(ctx, "staff", "GET", "/v1/slots", params=params)
    return [{k: s[k] for k in ("id", "doctor_name", "department_code", "department_name", "start_at", "end_at")}
            for s in rows]


@appointment.tool()
async def book_appointment(slot_id: str, confirmed: bool, ctx: Context, reason: str | None = None,
                           patient_id: str | None = None) -> dict:
    """Book a slot. Only allowed when the patient has explicitly confirmed this exact slot."""
    if confirmed is not True:
        raise ToolError("CONFIRMATION_REQUIRED: Patient confirmation required before booking")
    body = {"slot_id": slot_id, "reason": (reason or "")[:200] or None, "channel": "agent"}
    if patient_id:
        body["patient_id"] = patient_id
    return await _call(ctx, "appointment", "POST", "/v1/appointments", json=body)


@appointment.tool()
async def reschedule_appointment(appointment_id: str, new_slot_id: str, confirmed: bool, ctx: Context) -> dict:
    """Move an appointment to another slot. Requires explicit patient confirmation."""
    if confirmed is not True:
        raise ToolError("CONFIRMATION_REQUIRED: Patient confirmation required before rescheduling")
    return await _call(ctx, "appointment", "PUT", f"/v1/appointments/{appointment_id}/reschedule",
                       json={"new_slot_id": new_slot_id})


@appointment.tool()
async def cancel_appointment(appointment_id: str, confirmed: bool, ctx: Context, reason: str = "patient request") -> dict:
    """Cancel an appointment. Requires explicit patient confirmation."""
    if confirmed is not True:
        raise ToolError("CONFIRMATION_REQUIRED: Patient confirmation required before cancelling")
    return await _call(ctx, "appointment", "POST", f"/v1/appointments/{appointment_id}/cancel",
                       json={"reason": reason[:120]})


@appointment.tool()
async def list_my_appointments(ctx: Context, upcoming: bool = True) -> list[dict]:
    """The caller's appointments (patients only ever see their own)."""
    page = await _call(ctx, "appointment", "GET", "/v1/appointments", params={"upcoming": upcoming, "limit": 20})
    return page["items"]


# --- emr -----------------------------------------------------------------------------------------
emr = MCPServer("emr-mcp", instructions="Read clinical records and save approved summaries.")


@emr.tool()
async def get_encounter(encounter_id: str, ctx: Context) -> dict:
    """An encounter with notes, vitals, diagnoses, orders and prescriptions."""
    return await _call(ctx, "emr", "GET", f"/v1/encounters/{encounter_id}")


@emr.tool()
async def get_patient_summary(patient_id: str, ctx: Context) -> dict:
    """Allergies, diagnoses, recent encounters, prescriptions, lab orders and latest vitals."""
    return await _call(ctx, "emr", "GET", f"/v1/patients/{patient_id}/summary")


@emr.tool()
async def get_patient_vitals(patient_id: str, ctx: Context, limit: int = 5) -> list[dict]:
    """Most recent vital signs."""
    return await _call(ctx, "emr", "GET", f"/v1/patients/{patient_id}/vitals", params={"limit": limit})


@emr.tool()
async def get_allergies(patient_id: str, ctx: Context) -> list[dict]:
    """Active recorded allergies."""
    return await _call(ctx, "emr", "GET", f"/v1/patients/{patient_id}/allergies")


@emr.tool()
async def create_triage_note(encounter_id: str, content: str, ctx: Context) -> dict:
    """Record a triage note on an open encounter (nurse or doctor)."""
    return await _call(ctx, "emr", "POST", f"/v1/encounters/{encounter_id}/notes",
                       json={"note_type": "triage", "content": content})


@emr.tool()
async def save_summary(encounter_id: str, note_type: str, content: str, ctx: Context,
                       visible_to_patient: bool = False) -> dict:
    """Save a doctor-approved summary (encounter_summary, discharge_summary or result_explanation)."""
    return await _call(ctx, "emr", "POST", f"/v1/encounters/{encounter_id}/summaries",
                       json={"note_type": note_type, "content": content, "visible_to_patient": visible_to_patient})


# --- lab -----------------------------------------------------------------------------------------
lab = MCPServer("lab-mcp", instructions="Lab results, reference ranges, doctor alerts and result release.")


@lab.tool()
async def get_lab_results(order_id: str, ctx: Context) -> dict:
    """A lab order with results and flags."""
    return await _call(ctx, "lab", "GET", f"/v1/lab/orders/{order_id}")


@lab.tool()
async def get_reference_ranges(ctx: Context, codes: list[str] | None = None) -> list[dict]:
    """Configured reference and critical ranges."""
    rows = await _call(ctx, "lab", "GET", "/v1/tests")
    return [r for r in rows if not codes or r["code"] in {c.upper() for c in codes}]


@lab.tool()
async def notify_doctor(doctor_staff_id: str, order_id: str, test: str, flag: str, idempotency_key: str,
                        ctx: Context) -> dict:
    """Send an urgent critical-result alert to the ordering doctor (L3, rule-governed)."""
    return await _call(ctx, "notification", "POST", "/v1/notifications", json={
        "recipient_kind": "doctor", "recipient_ref": doctor_staff_id, "template_code": "CRITICAL_LAB_DOCTOR",
        "priority": "urgent", "idempotency_key": idempotency_key,
        "context": {"test": test, "flag": flag.replace("_", " "), "order": order_id[:8]}})


@lab.tool()
async def release_results(order_id: str, ctx: Context) -> dict:
    """Release results to the patient portal (doctor only, after approval)."""
    return await _call(ctx, "lab", "POST", f"/v1/lab/orders/{order_id}/release")


# --- pharmacy ------------------------------------------------------------------------------------
pharmacy = MCPServer("pharmacy-mcp", instructions="Prescription safety checks, formulary and stock.")


@pharmacy.tool()
async def get_prescription(prescription_id: str, ctx: Context) -> dict:
    """A prescription in the pharmacy queue, with deterministic safety warnings."""
    return await _call(ctx, "pharmacy", "GET", f"/v1/pharmacy/queue/{prescription_id}")


@pharmacy.tool()
async def check_medication_interactions(items: list[dict], ctx: Context, allergies: list[str] | None = None) -> list[dict]:
    """Interaction, allergy, dose and stock check. items: [{drug_code, dose_amount, frequency_per_day, quantity}]."""
    return await _call(ctx, "pharmacy", "POST", "/v1/pharmacy/check", json={
        "items": items, "allergies": [{"substance": a} for a in (allergies or [])]})


@pharmacy.tool()
async def check_stock(ctx: Context, drug_codes: list[str] | None = None) -> list[dict]:
    """Stock on hand against reorder levels."""
    rows = await _call(ctx, "pharmacy", "GET", "/v1/stock")
    return [r for r in rows if not drug_codes or r["drug_code"] in set(drug_codes)]


@pharmacy.tool()
async def get_formulary(ctx: Context, q: str | None = None) -> list[dict]:
    """Formulary entries (name, generic name, class, strength, maximum daily dose)."""
    return await _call(ctx, "pharmacy", "GET", "/v1/drugs", params={"q": q} if q else None)


# --- billing -------------------------------------------------------------------------------------
billing = MCPServer("billing-mcp", instructions="Invoices, tariffs and insurance claim pre-checks.")


@billing.tool()
async def get_invoice(invoice_id: str, ctx: Context) -> dict:
    """An itemised invoice with payments."""
    return await _call(ctx, "billing", "GET", f"/v1/invoices/{invoice_id}")


@billing.tool()
async def list_invoices(ctx: Context, patient_id: str | None = None) -> list[dict]:
    """Invoices (patients only see their own)."""
    return await _call(ctx, "billing", "GET", "/v1/invoices", params={"patient_id": patient_id} if patient_id else None)


@billing.tool()
async def precheck_claim(invoice_id: str, documents: list[str], ctx: Context) -> dict:
    """Run the insurance claim pre-check and list missing documents and coding issues."""
    return await _call(ctx, "billing", "POST", "/v1/claims/precheck",
                       json={"invoice_id": invoice_id, "documents": documents})


@billing.tool()
async def submit_claim(claim_id: str, ctx: Context) -> dict:
    """Submit a pre-checked claim to the (mock) insurer. L2: only after a billing officer approves."""
    return await _call(ctx, "billing", "POST", f"/v1/claims/{claim_id}/submit")


@billing.tool()
async def get_tariffs(ctx: Context) -> list[dict]:
    """The tariff schedule."""
    return await _call(ctx, "billing", "GET", "/v1/tariffs")


# --- operations and beds -------------------------------------------------------------------------
operations = MCPServer("operations-mcp", instructions="Aggregated operational metrics (no patient content).")


@operations.tool()
async def get_occupancy(ctx: Context) -> dict:
    """Bed occupancy by ward."""
    return await _call(ctx, "bed", "GET", "/v1/occupancy")


@operations.tool()
async def get_appointment_stats(ctx: Context, on_date: str | None = None) -> dict:
    """Appointments by status, channel and department, no-show rate and average OPD wait."""
    return await _call(ctx, "appointment", "GET", "/v1/appointments/stats",
                       params={"date": on_date} if on_date else None)


@operations.tool()
async def get_lab_stats(ctx: Context) -> dict:
    """Pending orders, turnaround by test group and critical alerts by status (24 h)."""
    return await _call(ctx, "lab", "GET", "/v1/lab/stats")


@operations.tool()
async def get_pharmacy_stats(ctx: Context) -> dict:
    """Verification queue, dispensing and low-stock items."""
    return await _call(ctx, "pharmacy", "GET", "/v1/pharmacy/stats")


@operations.tool()
async def get_billing_stats(ctx: Context) -> dict:
    """Invoices, revenue, collections, outstanding balance and claims (24 h)."""
    return await _call(ctx, "billing", "GET", "/v1/billing/stats")


@operations.tool()
async def get_messaging_health(ctx: Context) -> dict:
    """Outbox backlog, queue depth and dead letters per service."""
    out = {}
    for svc in ("appointment", "emr", "lab", "pharmacy", "billing", "notification"):
        try:
            out[svc] = await _call(ctx, svc, "GET", "/v1/ops/messaging")
        except Exception as exc:  # report, don't fail the whole brief
            out[svc] = {"error": type(exc).__name__}
    return out


beds = MCPServer("beds-mcp", instructions="Bed availability.")


@beds.tool()
async def check_bed_availability(ctx: Context, ward_type: str | None = None) -> dict:
    """Available beds by ward, optionally for one ward type (general, icu, private, pediatric)."""
    occ = await _call(ctx, "bed", "GET", "/v1/occupancy")
    wards = [w for w in occ["wards"] if not ward_type or w["ward_type"] == ward_type]
    return {"available": sum(w["available"] for w in wards), "wards": wards}


SERVERS = {"appointment": appointment, "emr": emr, "lab": lab, "pharmacy": pharmacy, "billing": billing,
           "operations": operations, "beds": beds}
