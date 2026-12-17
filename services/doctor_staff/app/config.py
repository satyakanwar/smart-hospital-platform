from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "staff-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/staff_db"
    hospital_timezone: str = "Asia/Kolkata"


settings = Settings()
