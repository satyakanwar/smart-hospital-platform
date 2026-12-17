from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "pharmacy-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/pharmacy_db"
    emr_url: str = "http://localhost:8005"


settings = Settings()
