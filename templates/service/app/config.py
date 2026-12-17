from sh_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "{{service_name}}"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/{{db_name}}"


settings = Settings()
