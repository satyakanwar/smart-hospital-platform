from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "lab-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/lab_db"
    critical_ack_target_s: int = 300  # doctor acknowledgement target; delivery target is 60 s
    critical_watch_interval_s: float = 15.0


settings = Settings()
