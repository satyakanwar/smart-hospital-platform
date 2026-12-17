from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "bed-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/bed_db"


settings = Settings()
