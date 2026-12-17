"""Clinical Records (EMR) service."""
from sh_common.app import create_app
from sh_common.db import Database

from .api import routes
from .config import settings
from .events import HANDLERS

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings=settings, title="Clinical Records (EMR) Service",
                 description="Encounters, vitals, notes with amendment history, diagnoses, allergies, "
                             "lab orders and prescriptions.",
                 db=db, routers=[routes.router], consumer_handlers=HANDLERS)
