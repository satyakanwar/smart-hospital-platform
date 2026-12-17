"""Test helpers: signing keys, tokens, throw-away databases and migrations. Never used in production."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ADMIN_URL = os.environ.get("TEST_PG_ADMIN_URL", "postgresql://postgres:postgres@localhost:5432/postgres")


@lru_cache
def keypair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    public = key.public_key().public_bytes(serialization.Encoding.PEM,
                                           serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return private, public


def make_token(role: str, *, sub: str | None = None, patient_id: str | None = None, staff_id: str | None = None,
               minutes: int = 15, issuer: str = "citycare-identity", audience: str = "citycare-platform",
               private_key: str | None = None) -> str:
    now = datetime.now(timezone.utc)
    claims = {"sub": sub or f"u-{uuid.uuid4().hex[:8]}", "role": role, "iat": now,
              "exp": now + timedelta(minutes=minutes), "iss": issuer, "aud": audience, "jti": uuid.uuid4().hex}
    if patient_id:
        claims["pid"] = patient_id
    if staff_id:
        claims["sid"] = staff_id
    return jwt.encode(claims, private_key or keypair()[0], algorithm="RS256", headers={"kid": "test"})


def auth(role: str, **kw) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(role, **kw)}"}


def _admin_conn():
    import psycopg2

    conn = psycopg2.connect(ADMIN_URL)
    conn.autocommit = True
    return conn


def recreate_database(name: str) -> str:
    conn = _admin_conn()
    with conn.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        cur.execute(f'CREATE DATABASE "{name}"')
    conn.close()
    base = ADMIN_URL.rsplit("/", 1)[0]
    return f"{base.replace('postgresql://', 'postgresql+asyncpg://')}/{name}"


def run_migrations(service_dir: Path, database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(service_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(service_dir / "migrations"))
    os.environ["DATABASE_URL"] = database_url
    command.upgrade(cfg, "head")


def configure_env(service_name: str, database_url: str, broker_url: str | None = None, **extra: str) -> None:
    os.environ.update({
        "SERVICE_NAME": service_name,
        "ENVIRONMENT": "test",
        "DATABASE_URL": database_url,
        "JWT_PUBLIC_KEY": keypair()[1],
        "MESSAGING_BACKEND": "pg" if broker_url else "none",
        "RUN_BACKGROUND_WORKERS": "false",
        "LOG_LEVEL": "WARNING",
    })
    if broker_url:
        os.environ["BROKER_DATABASE_URL"] = broker_url
    os.environ.update(extra)
