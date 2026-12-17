"""Pharmacy and Inventory service."""
from sh_common.app import create_app
from sh_common.db import Database

from .api import routes
from .config import settings
from .events import HANDLERS

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings=settings, title="Pharmacy and Inventory Service",
                 description="Formulary, stock batches, prescription verification with safety warnings, dispensing.",
                 db=db, routers=[routes.router], consumer_handlers=HANDLERS)
