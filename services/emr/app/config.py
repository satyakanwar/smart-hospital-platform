from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "emr-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/emr_db"


settings = Settings()
