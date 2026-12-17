from agent_common.config import AgentSettings


class Settings(AgentSettings):
    service_name: str = "agent-platform"
    uses_database: bool = True
    # Kill switch (runbook RB-06): false stops every agent action; the core platform keeps running.
    agents_enabled: bool = True
    messaging_backend: str = "pg"
    a2a_concierge_url: str = "http://localhost:8101"
    a2a_triage_url: str = "http://localhost:8102"
    a2a_clinical_docs_url: str = "http://localhost:8103"
    a2a_lab_results_url: str = "http://localhost:8104"
    a2a_pharmacy_safety_url: str = "http://localhost:8105"
    a2a_billing_insurance_url: str = "http://localhost:8106"
    a2a_operations_url: str = "http://localhost:8107"
    # Foundry-hosted variant of one agent (case study Phase 14); empty = use the self-hosted agent
    foundry_project_endpoint: str | None = None
    foundry_agent_id: str | None = None
    foundry_hosted_agent: str = "billing_insurance"
    notification_url: str = "http://localhost:8010"
    patient_url: str = "http://localhost:8002"
    checkpoint_backend: str = "postgres"  # postgres | memory
    approval_watch_interval_s: float = 30.0


settings = Settings()

ROLE_AGENTS = {  # which roles may use which agent (deny by default)
    "concierge": {"patient", "receptionist"},
    "triage": {"patient", "nurse", "doctor"},
    "clinical_docs": {"doctor"},
    "lab_results": {"doctor", "service"},
    "pharmacy_safety": {"pharmacist", "doctor", "service"},
    "billing_insurance": {"patient", "billing_officer"},
    "operations": {"admin"},
}


def agent_url(name: str) -> str:
    return getattr(settings, f"a2a_{name}_url")
