from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sh_common.messaging import EventEnvelope

from .api.routes import _cancel
from .models import Appointment


async def on_slot_blocked(session: AsyncSession, e: EventEnvelope) -> None:
    """A doctor blocked a slot: cancel the live booking for it, which notifies the patient."""
    appt = (await session.execute(select(Appointment).where(
        Appointment.slot_id == e.data["slot_id"], Appointment.status == "booked").with_for_update())).scalar_one_or_none()
    if appt:
        await _cancel(session, appt, "doctor unavailable")


HANDLERS = {"SlotBlocked": on_slot_blocked}
