"""Laboratory service."""
from sh_common.app import create_app
from sh_common.db import Database

from .api import routes
from .config import settings
from .events import HANDLERS, late_alert_watch

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings=settings, title="Laboratory Service",
                 description="Lab orders, results with reference ranges, critical-value alerts and release.",
                 db=db, routers=[routes.router], consumer_handlers=HANDLERS, background_tasks=[late_alert_watch])
