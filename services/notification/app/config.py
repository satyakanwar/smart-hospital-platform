from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "notification-service"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/notification_db"
    patient_url: str = "http://localhost:8002"
    staff_url: str = "http://localhost:8003"
    hospital_timezone: str = "Asia/Kolkata"
    dispatch_interval_s: float = 2.0
    max_attempts: int = 5
    mock_failure_rate: float = 0.0  # for drills: fraction of sends that fail
    role_addresses: str = "pharmacist=pharmacy-team@citycare.example;doctor=clinical-desk@citycare.example;" \
                          "billing_officer=billing@citycare.example;nurse=nursing-desk@citycare.example"


settings = Settings()
