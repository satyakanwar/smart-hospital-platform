"""Fixtures: a fresh database per test session, migrated with Alembic, and an in-process client."""
from pathlib import Path

import httpx
import pytest

from sh_common.testing import configure_env, recreate_database, run_migrations

SERVICE_DIR = Path(__file__).resolve().parents[1]
DB_URL = recreate_database("test_notification_db")
BROKER_URL = recreate_database("test_broker_notification_db")
configure_env("notification-service", DB_URL, BROKER_URL)
run_migrations(SERVICE_DIR, DB_URL)

from app.main import app  # noqa: E402  (import after the environment is configured)


@pytest.fixture(scope="session")
async def client():
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


@pytest.fixture(scope="session")
def state(client):
    return app.state
