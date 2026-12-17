from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from sh_common.app import SessionDep
from sh_common.audit import audit
from sh_common.auth import Principal, Role, require_roles
from sh_common.errors import BusinessRuleViolation, NotFound

from ..events import schedule
from ..models import Notification, Template
from ..schemas import AdHoc, NotificationOut, NotificationStats, TemplateIn, TemplateOut

router = APIRouter(prefix="/v1", tags=["notifications"])
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN))]


@router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(user: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.PATIENT, Role.SRE))],
                             session: SessionDep, patient_id: str | None = None,
                             status: str | None = None) -> list[NotificationOut]:
    stmt = select(Notification)
    if user.role == Role.PATIENT:
        stmt = stmt.where(Notification.patient_id == user.patient_id)
    elif patient_id:
        stmt = stmt.where(Notification.patient_id == patient_id)
    if status:
        stmt = stmt.where(Notification.status.in_(status.split(",")))
    rows = (await session.execute(stmt.order_by(Notification.created_at.desc()).limit(200))).scalars()
    return [NotificationOut.model_validate(n) for n in rows]


@router.post("/notifications", response_model=NotificationOut, status_code=201)
async def send(body: AdHoc, session: SessionDep,
               user: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.DOCTOR, Role.SERVICE))]):
    if await session.get(Template, body.template_code) is None:
        raise NotFound("Template not found")
    await schedule(session, key=f"adhoc:{body.idempotency_key}", kind=body.recipient_kind, ref=body.recipient_ref,
                   template=body.template_code, channel=body.channel, context=body.context, priority=body.priority,
                   patient_id=body.recipient_ref if body.recipient_kind == "patient" else None)
    audit(session, user, "create", "notification", body.idempotency_key, purpose="adhoc")
    await session.commit()
    n = (await session.execute(select(Notification).where(
        Notification.dedupe_key == f"adhoc:{body.idempotency_key}"))).scalar_one()
    return NotificationOut.model_validate(n)


@router.get("/notifications/stats", response_model=NotificationStats)
async def stats(_: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SRE, Role.SERVICE))],
                session: SessionDep) -> NotificationStats:
    now = datetime.now(timezone.utc)
    by = dict((await session.execute(select(Notification.status, func.count()).group_by(Notification.status))).all())
    sent = (await session.execute(select(func.count()).select_from(Notification).where(
        Notification.sent_at >= now - timedelta(hours=1)))).scalar_one()
    failed = (await session.execute(select(func.count()).select_from(Notification).where(
        Notification.status == "failed", Notification.created_at >= now - timedelta(hours=24)))).scalar_one()
    return NotificationStats(by_status=by, sent_last_hour=sent, failed_last_24h=failed,
                             pending=by.get("scheduled", 0) + by.get("retrying", 0))


@router.get("/notifications/{notification_id}", response_model=NotificationOut)
async def get_one(notification_id: str, _: Admin, session: SessionDep) -> NotificationOut:
    n = await session.get(Notification, notification_id)
    if n is None:
        raise NotFound("Notification not found")
    return NotificationOut.model_validate(n)


@router.post("/notifications/{notification_id}/retry", response_model=NotificationOut)
async def retry(notification_id: str, user: Admin, session: SessionDep) -> NotificationOut:
    n = await session.get(Notification, notification_id, with_for_update=True)
    if n is None:
        raise NotFound("Notification not found")
    if n.status != "failed":
        raise BusinessRuleViolation("Only failed notifications can be retried")
    n.status, n.attempts, n.scheduled_for = "scheduled", 0, datetime.now(timezone.utc)
    audit(session, user, "update", "notification", n.id, purpose="redrive")
    await session.commit()
    return NotificationOut.model_validate(n)


@router.get("/templates", response_model=list[TemplateOut])
async def templates(_: Admin, session: SessionDep) -> list[TemplateOut]:
    return [TemplateOut.model_validate(t) for t in (await session.execute(select(Template).order_by(Template.code))).scalars()]


@router.put("/templates/{code}", response_model=TemplateOut)
async def put_template(code: str, body: TemplateIn, user: Admin, session: SessionDep) -> TemplateOut:
    t = await session.get(Template, code)
    if t is None:
        session.add(t := Template(code=code, **body.model_dump()))
    else:
        for k, v in body.model_dump().items():
            setattr(t, k, v)
    audit(session, user, "update", "template", code, purpose="admin")
    await session.commit()
    return TemplateOut.model_validate(t)
