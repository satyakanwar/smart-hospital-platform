"""Recipient resolution, mock providers and the dispatcher (retries, backoff, failure handling)."""
from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from sh_common.errors import AppError
from sh_common.http_client import ServiceClient
from sh_common.messaging import publish_event
from sh_common.models import FailedWork

from .config import settings
from .models import MockDelivery, Notification, Template

log = logging.getLogger(__name__)


class SkipSend(Exception):
    pass


class ProviderError(Exception):
    pass


class _Safe(dict):
    def __missing__(self, key):
        return "-"


class Resolver:
    """Looks up where to send. Contact details are fetched at send time and never stored here."""

    async def address(self, n: Notification) -> str:
        if n.recipient_kind == "patient":
            c = await ServiceClient("patient-service", settings.patient_url).get(
                f"/v1/patients/{n.recipient_ref}/contact", as_service=True, params={"purpose": "notification"})
            if not c["communications_consent"] and n.priority != "urgent":
                raise SkipSend("patient has not consented to communications")
            addr = c["phone"] if n.channel == "sms" else c.get("email")
            if not addr:
                raise SkipSend(f"no {n.channel} address on file")
            return addr
        if n.recipient_kind == "doctor":
            staff = await ServiceClient("staff-service", settings.staff_url).get(f"/v1/staff/{n.recipient_ref}",
                                                                                as_service=True)
            return f"pager:{staff['id']}"
        roles = dict(p.split("=", 1) for p in settings.role_addresses.split(";") if "=" in p)
        if n.recipient_ref not in roles:
            raise SkipSend(f"no address configured for role {n.recipient_ref}")
        return roles[n.recipient_ref]


def mock_send(session, n: Notification, address: str, subject: str | None, body: str) -> str:
    if settings.mock_failure_rate and random.random() < settings.mock_failure_rate:
        raise ProviderError("mock provider rejected the message")
    d = MockDelivery(notification_id=n.id, channel=n.channel, address=address, subject=subject, body=body)
    session.add(d)
    return f"mock-{n.channel}-{d.id[:8] if d.id else n.id[:8]}"


async def dispatch_due(sessionmaker: async_sessionmaker, resolver: Resolver | None = None, limit: int = 20) -> int:
    resolver = resolver or Resolver()
    now = datetime.now(timezone.utc)
    async with sessionmaker() as session, session.begin():
        due = (await session.execute(select(Notification).where(
            Notification.status.in_(("scheduled", "retrying")), Notification.scheduled_for <= now)
            .order_by((Notification.priority == "urgent").desc(), Notification.scheduled_for)
            .limit(limit).with_for_update(skip_locked=True))).scalars().all()
        for n in due:
            n.attempts += 1
            try:
                tpl = await session.get(Template, n.template_code)
                if tpl is None:
                    raise SkipSend(f"template {n.template_code} missing")
                address = await resolver.address(n)
                ctx = _Safe(n.context)
                n.provider_message_id = mock_send(session, n, address,
                                                  tpl.subject.format_map(ctx) if tpl.subject else None,
                                                  tpl.body.format_map(ctx))
                n.status, n.sent_at, n.last_error = "sent", datetime.now(timezone.utc), None
                log.info("notification.sent", extra={"template": n.template_code, "channel": n.channel,
                                                     "priority": n.priority,
                                                     "delay_ms": int((n.sent_at - n.created_at).total_seconds() * 1000)})
            except SkipSend as exc:
                n.status, n.last_error = "skipped", str(exc)[:300]
                log.info("notification.skipped", extra={"template": n.template_code, "reason": str(exc)})
            except (AppError, ProviderError, Exception) as exc:  # transient: retry with backoff
                n.last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
                if n.attempts >= settings.max_attempts:
                    n.status = "failed"
                    session.add(FailedWork(kind="notification", reference=n.id, error_code="NOTIFICATION_FAILED",
                                           detail=n.last_error))
                    publish_event(session, "NotificationFailed", {"notification_id": n.id,
                                                                  "template": n.template_code},
                                  patient_id=n.patient_id)
                    log.error("notification.failed", extra={"template": n.template_code,
                                                            "error_code": "NOTIFICATION_FAILED"})
                else:
                    n.status = "retrying"
                    n.scheduled_for = now + timedelta(seconds=min(2 ** n.attempts * 5, 600))
                    log.warning("notification.retry", extra={"template": n.template_code, "attempt": n.attempts})
        return len(due)
