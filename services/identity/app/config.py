from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "identity-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/identity_db"
    messaging_backend: str = "none"  # identity publishes no domain events
    jwt_private_key: str | None = None  # PEM from Key Vault
    jwt_key_id: str = "citycare-1"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    # "client-id=secret;client-id2=secret2" (from Key Vault). Used for service-to-service tokens.
    service_clients: str = ""
    bootstrap_admin_username: str | None = None
    bootstrap_admin_password: str | None = None


settings = Settings()
