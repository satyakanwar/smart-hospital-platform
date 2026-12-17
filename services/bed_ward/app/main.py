"""Bed and Ward service."""
from sh_common.app import create_app
from sh_common.db import Database

from .api import routes
from .config import settings

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings=settings, title="Bed and Ward Service",
                 description="Wards, beds, admission, transfer, discharge and occupancy.",
                 db=db, routers=[routes.router])
