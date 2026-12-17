"""Configuration loaded from environment variables (Key Vault references in Azure)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class BaseServiceSettings(BaseSettings):
    """Settings every service shares. Services subclass this to add their own keys."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    service_name: str = "service"
    environment: str = "local"  # local | test | dev | prod
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/service_db"
    uses_database: bool = True  # False for stateless components (gateway, agent hosts, MCP tools)
    db_pool_size: int = 5
    db_max_overflow: int = 5

    # Messaging: "pg" (local PostgreSQL broker), "servicebus" (Azure / emulator), "none"
    messaging_backend: str = "pg"
    broker_database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/broker_db"
    servicebus_namespace: str | None = None  # e.g. sb-smarthosp.servicebus.windows.net (managed identity)
    servicebus_connection_string: str | None = None  # emulator only
    topology_file: str = str(REPO_ROOT / "events" / "topology.yaml")
    max_delivery_count: int = 10
    validate_contracts: bool = True  # consumers dead-letter events that break their JSON Schema
    outbox_poll_interval_s: float = 0.5
    consumer_poll_interval_s: float = 0.5
    run_background_workers: bool = True

    # Auth
    jwt_issuer: str = "citycare-identity"
    jwt_audience: str = "citycare-platform"
    jwt_public_key: str | None = None  # PEM; preferred in tests
    jwt_jwks_url: str | None = None  # e.g. http://identity:8000/.well-known/jwks.json
    identity_url: str = "http://localhost:8001"
    service_client_id: str | None = None
    service_client_secret: str | None = None

    # Privacy
    patient_ref_hmac_key: str | None = None

    # Telemetry
    otel_exporter_otlp_endpoint: str | None = None
    applicationinsights_connection_string: str | None = None

    # Outbound calls
    http_timeout_s: float = 5.0
    http_retries: int = 3
    circuit_failure_threshold: int = 5
    circuit_reset_s: float = 30.0

    @model_validator(mode="after")
    def _require_secrets_outside_local(self) -> "BaseServiceSettings":
        if self.environment in {"local", "test"}:
            if not self.patient_ref_hmac_key:
                # Development-only key so local runs work; never used in dev/prod (validator below).
                self.patient_ref_hmac_key = "local-development-only-key"
            return self
        if not self.patient_ref_hmac_key:
            raise ValueError("CONFIG_ERROR: PATIENT_REF_HMAC_KEY must be set outside local/test")
        if not (self.jwt_public_key or self.jwt_jwks_url):
            raise ValueError("CONFIG_ERROR: JWT_PUBLIC_KEY or JWT_JWKS_URL must be set")
        # The built-in localhost defaults exist for development only; deployed services must be configured.
        for name in ("database_url", "broker_database_url"):
            if "postgres:postgres@localhost" in getattr(self, name) and (
                    (name == "database_url" and self.uses_database) or
                    (name == "broker_database_url" and self.messaging_backend == "pg")):
                raise ValueError(f"CONFIG_ERROR: {name.upper()} must be set outside local/test")
        return self


_settings: BaseServiceSettings | None = None


def set_settings(settings: BaseServiceSettings) -> None:
    global _settings
    _settings = settings


def get_settings() -> BaseServiceSettings:
    global _settings
    if _settings is None:
        _settings = BaseServiceSettings()
    return _settings


@lru_cache
def repo_root() -> Path:
    return REPO_ROOT
