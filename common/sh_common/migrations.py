"""Shared Alembic environment: each service's migrations/env.py calls run(target_metadata)."""
from __future__ import annotations

import os

from alembic import context
from sqlalchemy import engine_from_config, pool


def sync_url(url: str) -> str:
    return url.replace("+asyncpg", "+psycopg2")


def run(target_metadata) -> None:
    config = context.config
    url = sync_url(os.environ.get("DATABASE_URL") or config.get_main_option("sqlalchemy.url"))
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=target_metadata, literal_binds=True, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = url
    engine = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
