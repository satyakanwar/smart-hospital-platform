"""Patient service: registration, demographics, consent and search."""
from sh_common.app import create_app
from sh_common.db import Database

from .api import patients
from .config import settings

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings=settings, title="Patient Service",
                 description="Registration with duplicate check, demographics, consent and patient search.",
                 db=db, routers=[patients.router])
