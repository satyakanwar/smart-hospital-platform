"""Billing and Insurance service."""
from sh_common.app import create_app
from sh_common.db import Database

from .api import routes
from .config import settings
from .events import HANDLERS

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings=settings, title="Billing and Insurance Service",
                 description="Charges from events, itemised invoices with PDF, payments and claim pre-check.",
                 db=db, routers=[routes.router], consumer_handlers=HANDLERS)
