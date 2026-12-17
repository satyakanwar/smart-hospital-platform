"""Audit trail for every read and write of restricted data."""
from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from .auth import Principal
from .context import get_correlation_id
from .models import AuditRecord
from .privacy import patient_ref

log = logging.getLogger("audit")


def audit(session: AsyncSession, principal: Principal | None, action: str, resource_type: str,
          resource_id: str | None = None, patient_id: str | None = None, purpose: str | None = None,
          outcome: str = "success", source_ip: str | None = None) -> None:
    """Add an audit row to the caller's transaction and emit an audit log line (no personal data)."""
    ref = patient_ref(patient_id)
    actor_sub = principal.sub if principal else "system"
    actor_role = principal.role if principal else "system"
    session.add(AuditRecord(actor_sub=actor_sub, actor_role=actor_role, action=action,
                            resource_type=resource_type, resource_id=resource_id, patient_ref=ref,
                            purpose=purpose, outcome=outcome, correlation_id=get_correlation_id(),
                            source_ip=source_ip))
    log.info("audit.%s" % action, extra={"audit": True, "user_role": actor_role, "resource_type": resource_type,
                                         "resource_id": resource_id, "patient_ref": ref, "purpose": purpose,
                                         "outcome": outcome})


async def enforce_patient_scope(session: AsyncSession, principal: Principal, patient_id: str,
                                resource_type: str) -> None:
    """Patient-scope check that also leaves an audit record when access is refused (test T2)."""
    from .auth import ensure_patient_scope
    from .errors import Forbidden

    try:
        ensure_patient_scope(principal, patient_id)
    except Forbidden:
        audit(session, principal, "read", resource_type, None, patient_id=patient_id, outcome="denied",
              purpose="patient_scope")
        await session.commit()
        raise
