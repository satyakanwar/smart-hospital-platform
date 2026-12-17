"""Orchestrator Agent service (LangGraph): routes requests to the seven A2A agents, enforces guardrails,
pauses for human approval and audits every run."""
from fastapi import FastAPI

from sh_common.app import create_app
from sh_common.db import Database

from . import events
from .api import router
from .config import settings
from .events import HANDLERS, approval_watch
from .graph import build_graph, deps

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


async def _startup(app: FastAPI) -> None:
    deps.sessionmaker = db.sessionmaker
    events.APP["app"] = app
    if settings.checkpoint_backend == "postgres":
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg_pool import AsyncConnectionPool

        url = settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
        pool = AsyncConnectionPool(url, max_size=5, kwargs={"autocommit": True, "prepare_threshold": 0}, open=False)
        await pool.open()
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        app.state.checkpoint_pool = pool
    else:
        from langgraph.checkpoint.memory import InMemorySaver

        saver = InMemorySaver()
    app.state.graph = build_graph(saver)


app = create_app(settings=settings, title="Orchestrator Agent",
                 description="LangGraph orchestration, A2A delegation, guardrails and human approvals.",
                 db=db, routers=[router], consumer_handlers=HANDLERS, on_startup=[_startup],
                 background_tasks=[approval_watch])
