from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "patient-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/patient_db"


settings = Settings()
