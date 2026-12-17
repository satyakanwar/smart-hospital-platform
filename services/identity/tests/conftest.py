"""Fixtures: a fresh database per test session, migrated with Alembic, and an in-process client."""
from pathlib import Path

import httpx
import pytest

from sh_common.testing import configure_env, keypair, recreate_database, run_migrations

SERVICE_DIR = Path(__file__).resolve().parents[1]
DB_URL = recreate_database("test_identity_db")
BROKER_URL = recreate_database("test_broker_identity_db")
configure_env("identity-service", DB_URL, None, JWT_PRIVATE_KEY=keypair()[0], JWT_KEY_ID="test",
              SERVICE_CLIENTS="notification-service=s3cret-notification-0001")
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
