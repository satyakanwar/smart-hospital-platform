import logging

from sqlalchemy.ext.asyncio import AsyncSession

from sh_common.errors import AppError
from sh_common.http_client import ServiceClient
from sh_common.messaging import EventEnvelope

from .config import settings
from .models import QueuedPrescription
from .safety import check_items

log = logging.getLogger(__name__)


def emr_client() -> ServiceClient:
    return ServiceClient("emr-service", settings.emr_url)


async def on_prescription_issued(session: AsyncSession, e: EventEnvelope) -> None:
    if await session.get(QueuedPrescription, e.data["prescription_id"]) is not None:
        return
    allergies, warnings = None, []
    try:
        allergies = await emr_client().get(f"/v1/patients/{e.data['patient_id']}/allergies", as_service=True)
    except AppError as exc:
        # Never block the queue on the EMR: flag that the allergy check must be done by hand.
        log.warning("pharmacy.allergy_lookup_failed", extra={"error_code": exc.code})
        warnings.append({"type": "allergy_check_unavailable", "severity": "moderate", "drug_code": "*",
                         "message": "Allergy record could not be retrieved; check allergies manually",
                         "source": "EMR unavailable"})
    warnings += await check_items(session, e.data["items"], allergies)
    session.add(QueuedPrescription(prescription_id=e.data["prescription_id"], patient_id=e.data["patient_id"],
                                   encounter_id=e.data.get("encounter_id"), prescriber_id=e.data["prescriber_id"],
                                   items=e.data["items"], safety_warnings=warnings))


HANDLERS = {"PrescriptionIssued": on_prescription_issued}
