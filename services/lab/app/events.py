import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sh_common.messaging import EventEnvelope, PoisonMessage
from sh_common.metrics import M

from .config import settings
from .models import CriticalAlert, LabOrder

log = logging.getLogger(__name__)


async def on_lab_ordered(session: AsyncSession, e: EventEnvelope) -> None:
    if not e.data.get("tests"):
        raise PoisonMessage("LabOrdered without tests")
    if await session.get(LabOrder, e.data["order_id"]) is None:
        session.add(LabOrder(id=e.data["order_id"], patient_id=e.data["patient_id"],
                             encounter_id=e.data.get("encounter_id"), ordering_doctor_id=e.data["ordering_doctor_id"],
                             tests=e.data["tests"], priority=e.data.get("priority", "routine"),
                             ordered_at=e.occurred_at))


HANDLERS = {"LabOrdered": on_lab_ordered}


async def mark_late_alerts(sessionmaker) -> int:
    """Critical alerts not acknowledged within the target become 'late' (Sev 1 alert in Azure Monitor)."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=settings.critical_ack_target_s)
    async with sessionmaker() as session, session.begin():
        rows = (await session.execute(select(CriticalAlert).where(
            CriticalAlert.status == "sent", CriticalAlert.detected_at < cutoff).with_for_update())).scalars().all()
        for a in rows:
            a.status, a.late = "late", True
            M.lab_critical_alerts().add(1, {"status": "late"})
            log.error("lab.critical_alert_late", extra={"alert_id": a.id, "test_code": a.test_code,
                                                        "error_code": "CRITICAL_ALERT_LATE"})
    return len(rows)


async def late_alert_watch(app: FastAPI, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await mark_late_alerts(app.state.db.sessionmaker)
        except Exception:
            log.exception("lab.late_watch_error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.critical_watch_interval_s)
        except asyncio.TimeoutError:
            pass
