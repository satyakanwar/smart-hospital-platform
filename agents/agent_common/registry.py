"""Agent registry used by the A2A host (one image, one container app per agent)."""
from importlib import import_module

AGENTS = {
    "concierge": ("concierge.agent", "ConciergeAgent"),
    "triage": ("triage.agent", "TriageAgent"),
    "clinical_docs": ("clinical_docs.agent", "ClinicalDocsAgent"),
    "lab_results": ("lab_results.agent", "LabResultsAgent"),
    "pharmacy_safety": ("pharmacy_safety.agent", "PharmacySafetyAgent"),
    "billing_insurance": ("billing_insurance.agent", "BillingInsuranceAgent"),
    "operations": ("operations.agent", "OperationsAgent"),
}


def load(name: str):
    module, cls = AGENTS[name]
    return getattr(import_module(module), cls)()
