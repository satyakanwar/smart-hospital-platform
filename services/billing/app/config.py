from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "billing-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/billing_db"
    patient_url: str = "http://localhost:8002"
    tax_rate: float = 0.0  # healthcare services; configurable per tariff policy
    # Document storage: "local" writes to INVOICE_DIR; "blob" uses Azure Blob Storage with managed identity
    storage_backend: str = "local"
    invoice_dir: str = "/tmp/citycare-invoices"
    blob_account_url: str | None = None
    blob_connection_string: str | None = None  # optional; managed identity is used when empty
    blob_container: str = "invoices"
    preauth_threshold: float = 50000.0
    known_insurers: str = "SafeCare Health,National Mutual Insurance,Apollo Shield,Star Wellness"


settings = Settings()
