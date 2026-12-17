"""Keeps slot status in step with appointments (eventual consistency; the Appointment service's
unique constraint is the source of truth for double-booking)."""
from sqlalchemy.ext.asyncio import AsyncSession

from sh_common.messaging import EventEnvelope

from .models import Slot


async def _set(session: AsyncSession, slot_id: str | None, status: str, appointment_id: str | None) -> None:
    if not slot_id:
        return
    slot = await session.get(Slot, slot_id, with_for_update=True)
    if slot is None or slot.status == "blocked":
        return
    slot.status, slot.appointment_id = status, appointment_id


async def on_booked(session: AsyncSession, e: EventEnvelope) -> None:
    await _set(session, e.data["slot_id"], "booked", e.data["appointment_id"])


async def on_cancelled(session: AsyncSession, e: EventEnvelope) -> None:
    await _set(session, e.data["slot_id"], "free", None)


async def on_rescheduled(session: AsyncSession, e: EventEnvelope) -> None:
    await _set(session, e.data["old_slot_id"], "free", None)
    await _set(session, e.data["slot_id"], "booked", e.data["appointment_id"])


HANDLERS = {"AppointmentBooked": on_booked, "AppointmentCancelled": on_cancelled,
            "AppointmentRescheduled": on_rescheduled}
