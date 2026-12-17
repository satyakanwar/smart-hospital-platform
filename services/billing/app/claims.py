"""Claim pre-check rules (BIL-2): missing documents and coding issues before submission."""
from __future__ import annotations

from .config import settings
from .models import Invoice

REQUIRED_DOCS = {
    "opd": ["invoice", "prescription", "id_proof", "insurance_card"],
    "ipd": ["invoice", "discharge_summary", "id_proof", "insurance_card", "admission_note"],
}


def precheck(inv: Invoice, insurer: str | None, policy_number: str | None, documents: list[str]) -> list[dict]:
    findings: list[dict] = []
    known = [i.strip() for i in settings.known_insurers.split(",")]
    if not insurer or not policy_number:
        findings.append({"severity": "blocking", "code": "NO_POLICY",
                         "message": "Patient has no insurer or policy number on record"})
    elif insurer not in known:
        findings.append({"severity": "blocking", "code": "UNKNOWN_INSURER",
                         "message": f"Insurer '{insurer}' is not on the hospital's empanelled list"})
    required = list(REQUIRED_DOCS[inv.type])
    if any(c.category == "lab" for c in inv.lines):
        required.append("lab_reports")
    missing = [d for d in required if d not in set(documents)]
    for d in missing:
        findings.append({"severity": "blocking", "code": "MISSING_DOCUMENT", "message": f"Missing document: {d}",
                         "document": d})
    for c in inv.lines:
        if not c.insurance_covered:
            findings.append({"severity": "warning", "code": "NOT_COVERED",
                             "message": f"{c.code} ({c.description}) is not covered; patient pays {c.amount:,.2f}"})
        if c.amount <= 0 or not c.code:
            findings.append({"severity": "blocking", "code": "CODING_ERROR",
                             "message": f"Line {c.code or '?'} has no code or a zero amount"})
    if inv.type == "ipd" and inv.total > settings.preauth_threshold and "preauthorisation" not in documents:
        findings.append({"severity": "blocking", "code": "PREAUTH_REQUIRED",
                         "message": f"Inpatient claims above {settings.preauth_threshold:,.0f} need pre-authorisation"})
    return findings


def claimable_amount(inv: Invoice) -> float:
    return round(sum(c.amount for c in inv.lines if c.insurance_covered), 2)
