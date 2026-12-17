"""Appointment service: booking with double-booking protection, check-in and waiting list."""
from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm.exc import StaleDataError

from sh_common.app import create_app
from sh_common.context import get_correlation_id
from sh_common.db import Database

from .api import routes
from .config import settings
from .events import HANDLERS

db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings=settings, title="Appointment Service",
                 description="Booking, rescheduling, cancellation, check-in, consultation flow and waiting list.",
                 db=db, routers=[routes.router], consumer_handlers=HANDLERS)


@app.exception_handler(StaleDataError)
async def _stale(_: Request, __: StaleDataError):
    return JSONResponse(status_code=409, content={"error": {
        "code": "DB_CONFLICT", "message": "The appointment was changed by someone else; reload and retry",
        "correlation_id": get_correlation_id()}})
