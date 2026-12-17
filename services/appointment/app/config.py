from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "appointment-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_db"
    staff_url: str = "http://localhost:8003"
    hospital_timezone: str = "Asia/Kolkata"


settings = Settings()
