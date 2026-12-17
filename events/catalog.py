"""Event catalogue: the data contract of every event. `python events/catalog.py` regenerates
events/schemas/*.json (JSON Schema draft 2020-12) and events/CATALOG.md.

Rules: identifiers and codes only - no names, contact details, clinical free text or lab values.
Add optional fields freely; a breaking change needs a new event_version and a new schema file.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

S, I, N, B, A, O = "string", "integer", "number", "boolean", "array", "object"

# event_type: (required fields {name: type}, optional fields {name: type}, description)
CATALOG: dict[str, tuple[dict, dict, str]] = {
    "PatientRegistered": ({"patient_id": S, "mrn": S}, {"channel": S}, "A new patient record exists"),
    "PatientUpdated": ({"patient_id": S, "fields": A}, {}, "Demographics or contact details changed"),
    "SlotsPublished": ({"from_date": S, "days": I, "created": I}, {"doctor_id": S}, "Bookable slots generated"),
    "SlotBlocked": ({"slot_id": S, "doctor_id": S}, {"appointment_id": S}, "A doctor blocked a slot"),
    "AppointmentBooked": ({"appointment_id": S, "patient_id": S, "doctor_id": S, "slot_id": S, "slot": S,
                           "department_code": S, "channel": S}, {"doctor_name": S}, "A slot was booked"),
    "AppointmentRescheduled": ({"appointment_id": S, "patient_id": S, "doctor_id": S, "slot_id": S, "slot": S,
                                "old_slot_id": S, "department_code": S}, {"doctor_name": S, "channel": S},
                               "An appointment moved to another slot"),
    "AppointmentCancelled": ({"appointment_id": S, "patient_id": S, "slot_id": S, "slot": S},
                             {"reason": S, "doctor_id": S, "doctor_name": S, "department_code": S, "channel": S},
                             "An appointment was cancelled"),
    "PatientCheckedIn": ({"appointment_id": S, "patient_id": S, "doctor_id": S, "time": S},
                         {"department_code": S, "slot_id": S, "slot": S, "channel": S, "doctor_name": S},
                         "Patient arrived; EMR opens the encounter"),
    "AppointmentNoShow": ({"appointment_id": S, "patient_id": S}, {"department_code": S, "doctor_id": S,
                                                                   "slot_id": S, "slot": S, "channel": S,
                                                                   "doctor_name": S}, "Patient did not attend"),
    "LabOrdered": ({"order_id": S, "patient_id": S, "tests": A, "ordering_doctor_id": S},
                   {"encounter_id": S, "priority": S}, "Doctor ordered lab tests"),
    "PrescriptionIssued": ({"prescription_id": S, "patient_id": S, "prescriber_id": S, "items": A},
                           {"encounter_id": S}, "Doctor issued a prescription (drug codes and doses only)"),
    "EncounterClosed": ({"encounter_id": S, "patient_id": S, "type": S, "services": A},
                        {"doctor_id": S, "department_code": S, "appointment_id": S}, "Consultation finished"),
    "LabResultReady": ({"order_id": S, "patient_id": S, "result_ref": S, "abnormal": B},
                       {"encounter_id": S, "critical": B, "tests": A, "ordering_doctor_id": S},
                       "Results entered (values stay in the Lab service)"),
    "CriticalLabValueDetected": ({"alert_id": S, "order_id": S, "patient_id": S, "test": S, "flag": S,
                                  "ordering_doctor_id": S}, {"result_id": S, "detected_at": S},
                                 "A configured critical threshold was crossed"),
    "CriticalLabValueAcknowledged": ({"alert_id": S, "order_id": S, "acknowledged_by": S},
                                     {"seconds_to_ack": N}, "Doctor acknowledged a critical value"),
    "MedicationDispensed": ({"prescription_id": S, "patient_id": S, "items": A}, {"encounter_id": S},
                            "Pharmacy dispensed medicines"),
    "StockBelowReorderLevel": ({"drug_code": S, "level": I, "reorder_level": I}, {"drug_id": S},
                               "Stock fell to or below its reorder level"),
    "InvoiceGenerated": ({"invoice_id": S, "invoice_number": S, "patient_id": S, "type": S, "amount": N}, {},
                         "An itemised invoice was issued"),
    "PaymentReceived": ({"invoice_id": S, "patient_id": S, "amount": N, "method": S}, {"status": S},
                        "A payment was recorded"),
    "ClaimPrechecked": ({"claim_id": S, "invoice_id": S, "ready": B}, {"blocking": I},
                        "An insurance claim was pre-checked"),
    "PatientAdmitted": ({"admission_id": S, "patient_id": S, "bed_id": S, "ward_code": S, "admitted_at": S},
                        {"ward_type": S, "attending_doctor_id": S}, "Patient admitted to a bed"),
    "PatientTransferred": ({"admission_id": S, "patient_id": S, "from_bed_id": S, "to_bed_id": S}, {},
                           "Patient moved to another bed"),
    "PatientDischarged": ({"admission_id": S, "patient_id": S, "bed_id": S, "discharged_at": S},
                          {"ward_code": S, "cancelled": B}, "Patient discharged (or admission cancelled)"),
    "NotificationSent": ({"notification_id": S, "template": S}, {}, "A notification was delivered"),
    "NotificationFailed": ({"notification_id": S, "template": S}, {}, "A notification failed after retries"),
    "ApprovalRequested": ({"approval_id": S, "agent": S, "kind": S, "role": S}, {"patient_ref": S},
                          "An agent action awaits human approval"),
    "ApprovalDecided": ({"approval_id": S, "agent": S, "outcome": S}, {"decided_by_role": S, "wait_ms": I},
                        "A human approved, rejected or let an approval expire"),
}

ENVELOPE = {
    "type": "object", "additionalProperties": False,
    "required": ["event_id", "event_type", "event_version", "occurred_at", "producer", "correlation_id", "data"],
    "properties": {
        "event_id": {"type": "string", "minLength": 8}, "event_type": {"type": "string"},
        "event_version": {"type": "integer", "minimum": 1}, "occurred_at": {"type": "string", "format": "date-time"},
        "producer": {"type": "string"}, "correlation_id": {"type": "string"},
        "traceparent": {"type": ["string", "null"]},
        "patient_ref": {"type": ["string", "null"], "pattern": "^p_[0-9a-f]{12}$"},
    },
}
FORBIDDEN_KEYS = ["first_name", "last_name", "name", "phone", "email", "address", "date_of_birth", "content",
                  "note", "notes", "value", "chief_complaint", "insurance_number"]


def schema_for(event_type: str) -> dict:
    required, optional, desc = CATALOG[event_type]
    props = {**{k: {"type": t} for k, t in required.items()}, **{k: {"type": [t, "null"]} for k, t in optional.items()}}
    data = {"type": "object", "required": list(required), "properties": props,
            "not": {"anyOf": [{"required": [k]} for k in FORBIDDEN_KEYS]}}
    env = json.loads(json.dumps(ENVELOPE))
    env["properties"]["event_type"] = {"const": event_type}
    env["properties"]["data"] = data
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": f"{event_type}.v1.json",
            "title": event_type, "description": desc, **env}


def main(check: bool = False) -> None:
    files: dict[Path, str] = {}
    root = Path(__file__).parent
    out = root / "schemas"
    out.mkdir(exist_ok=True)
    topo = yaml.safe_load((root / "topology.yaml").read_text())
    lines = ["# Event catalogue", "", "Generated by `python events/catalog.py`. Every event uses the common envelope "
             "(case study section 4.3).", "", "| Event | Topic | Producer | Consumers | Required data fields | Meaning |",
             "| --- | --- | --- | --- | --- | --- |"]
    for et in CATALOG:
        files[out / f"{et}.v1.json"] = json.dumps(schema_for(et), indent=2) + "\n"
        topic = next(t for t, s in topo["topics"].items() if et in s["events"])
        consumers = [c for c, ts in topo["subscriptions"].items() if et in ts.get(topic, [])]
        lines.append(f"| {et} | {topic} | {topo['topics'][topic]['producer']} | {', '.join(consumers) or '-'} | "
                     f"{', '.join(CATALOG[et][0])} | {CATALOG[et][2]} |")
    files[root / "CATALOG.md"] = "\n".join(lines) + "\n"
    if check:  # CI: fail when generated files were edited by hand or not regenerated
        stale = [str(p.name) for p, c in files.items() if not p.exists() or p.read_text() != c]
        if stale:
            raise SystemExit(f"stale generated files (run python events/catalog.py): {stale}")
        print(f"{len(CATALOG)} schemas up to date")
        return
    for p, c in files.items():
        p.write_text(c)
    print(f"wrote {len(CATALOG)} schemas")


if __name__ == "__main__":
    import sys
    main(check="--check" in sys.argv)
