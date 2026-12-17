"""Doctor and Staff service: departments, staff, schedules and slots."""
from sh_common.app import create_app
from sh_common.db import Database

from .api import routes
from .config import settings
from .events import HANDLERS

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings=settings, title="Doctor and Staff Service",
                 description="Departments, doctors and staff, weekly schedules and bookable slots.",
                 db=db, routers=[routes.router], consumer_handlers=HANDLERS)
