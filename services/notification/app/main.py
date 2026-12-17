"""Notification service: templates, scheduling, mock SMS/e-mail delivery, retries."""
from fastapi import FastAPI

from sh_common.app import create_app
from sh_common.db import Database

from .api import routes
from .config import settings
from .events import HANDLERS, dispatcher
from .models import Template
from .templates import DEFAULTS

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


async def install_templates(app: FastAPI) -> None:
    async with db.sessionmaker() as s, s.begin():
        for code, channel, subject, body in DEFAULTS:
            if await s.get(Template, code) is None:
                s.add(Template(code=code, channel=channel, subject=subject, body=body))


app = create_app(settings=settings, title="Notification Service",
                 description="Reminders and alerts by mock SMS and e-mail, with retries and delivery status.",
                 db=db, routers=[routes.router], consumer_handlers=HANDLERS, on_startup=[install_templates],
                 background_tasks=[dispatcher])
