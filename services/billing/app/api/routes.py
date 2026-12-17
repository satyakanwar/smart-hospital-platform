"""Tariffs, charges, invoices, payments and insurance claim pre-check (BIL-1, BIL-2)."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, select

from sh_common.app import SessionDep
from sh_common.audit import audit, enforce_patient_scope
from sh_common.auth import Principal, Role, require_roles
from sh_common.errors import AppError, BusinessRuleViolation, NotFound, ValidationFailed
from sh_common.http_client import ServiceClient
from sh_common.messaging import publish_event
from sh_common.metrics import M

from .. import claims as claim_rules
from ..config import settings
from ..documents import load, render_invoice_pdf, store
from ..models import Charge, Claim, Invoice, Payment, Tariff
from ..schemas import (BillingStats, ChargeOut, ClaimOut, InvoiceCreate, InvoiceOut, PaymentIn, PrecheckIn,
                       TariffIn, TariffOut)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["billing"])
Officer = Annotated[Principal, Depends(require_roles(Role.BILLING))]
InvoiceReader = Annotated[Principal, Depends(require_roles(Role.BILLING, Role.ADMIN, Role.PATIENT))]


def patient_client() -> ServiceClient:
    return ServiceClient("patient-service", settings.patient_url)


async def _patient_info(patient_id: str, token: str | None = None) -> dict:
    try:
        return await patient_client().get(f"/v1/patients/{patient_id}", params={"purpose": "billing"},
                                          token=token, as_service=token is None)
    except AppError as exc:
        log.warning("billing.patient_lookup_failed", extra={"error_code": exc.code})
        return {}


@router.get("/tariffs", response_model=list[TariffOut])
async def tariffs(_: Annotated[Principal, Depends(require_roles(Role.BILLING, Role.ADMIN, Role.PATIENT,
                                                                Role.SERVICE))],
                  session: SessionDep) -> list[TariffOut]:
    rows = (await session.execute(select(Tariff).order_by(Tariff.category, Tariff.code))).scalars()
    return [TariffOut.model_validate(t) for t in rows]


@router.put("/tariffs/{code}", response_model=TariffOut)
async def upsert_tariff(code: str, body: TariffIn, user: Annotated[Principal, Depends(require_roles(
        Role.ADMIN, Role.BILLING))], session: SessionDep) -> TariffOut:
    if code != body.code:
        raise ValidationFailed("Code in path and body differ")
    t = await session.get(Tariff, code)
    if t is None:
        session.add(t := Tariff(**body.model_dump()))
    else:
        for k, v in body.model_dump().items():
            setattr(t, k, v)
    audit(session, user, "update", "tariff", code, purpose="tariff")
    await session.commit()
    return TariffOut.model_validate(t)


@router.get("/charges", response_model=list[ChargeOut])
async def charges(_: Officer, session: SessionDep, patient_id: str, status: str = "open") -> list[ChargeOut]:
    rows = (await session.execute(select(Charge).where(Charge.patient_id == patient_id, Charge.status == status)
                                  .order_by(Charge.created_at))).scalars()
    return [ChargeOut.model_validate(c) for c in rows]


async def build_invoice(session, patient_id: str, *, encounter_id: str | None = None,
                        admission_id: str | None = None, discount: float = 0.0,
                        patient_label: str | None = None) -> Invoice:
    """Collects open charges into an itemised invoice; shared by the API and the discharge saga."""
    stmt = select(Charge).where(Charge.patient_id == patient_id, Charge.status == "open").with_for_update()
    if admission_id:
        stmt = stmt.where((Charge.admission_id == admission_id) | (Charge.admission_id.is_(None)))
    elif encounter_id:
        stmt = stmt.where(Charge.encounter_id == encounter_id)
    lines = (await session.execute(stmt)).scalars().all()
    if not lines:
        raise BusinessRuleViolation("There are no open charges to invoice", code="NO_CHARGES")
    subtotal = round(sum(c.amount for c in lines), 2)
    if discount > subtotal:
        raise ValidationFailed("Discount exceeds subtotal")
    tax = round((subtotal - discount) * settings.tax_rate, 2)
    inv = Invoice(id=str(uuid.uuid4()), patient_id=patient_id, type="ipd" if admission_id else "opd",
                  encounter_id=encounter_id, admission_id=admission_id, subtotal=subtotal, tax=tax,
                  discount=discount, total=round(subtotal - discount + tax, 2))
    session.add(inv)
    await session.flush()
    for c in lines:
        c.status, c.invoice_id = "invoiced", inv.id
    await session.flush()
    await session.refresh(inv, ["lines", "payments", "number"])
    assert abs(sum(c.amount for c in inv.lines) - inv.subtotal) < 0.01  # totals reconcile
    inv.pdf_path = await store(f"{inv.patient_id}/{inv.invoice_number}.pdf",
                               render_invoice_pdf(inv, patient_label or f"Patient {patient_id[:8]}"))
    publish_event(session, "InvoiceGenerated", {"invoice_id": inv.id, "invoice_number": inv.invoice_number,
                                                "patient_id": patient_id, "type": inv.type, "amount": inv.total},
                  patient_id=patient_id)
    M.invoices_generated().add(1, {"type": inv.type})
    return inv


@router.post("/invoices", response_model=InvoiceOut, status_code=201)
async def create_invoice(body: InvoiceCreate, user: Officer, session: SessionDep) -> InvoiceOut:
    info = await _patient_info(body.patient_id, token=user.raw_token)
    label = f"{info.get('first_name', '')} {info.get('last_name', '')} ({info.get('mrn', body.patient_id[:8])})"
    inv = await build_invoice(session, body.patient_id, encounter_id=body.encounter_id,
                              admission_id=body.admission_id, discount=body.discount, patient_label=label.strip())
    audit(session, user, "create", "invoice", inv.id, patient_id=body.patient_id, purpose="billing")
    await session.commit()
    return InvoiceOut.model_validate(inv)


@router.get("/invoices", response_model=list[InvoiceOut])
async def list_invoices(user: InvoiceReader, session: SessionDep, patient_id: str | None = None,
                        status: str | None = None) -> list[InvoiceOut]:
    stmt = select(Invoice)
    if user.role == Role.PATIENT:
        patient_id = user.patient_id
    if patient_id:
        stmt = stmt.where(Invoice.patient_id == patient_id)
    if status:
        stmt = stmt.where(Invoice.status.in_(status.split(",")))
    rows = (await session.execute(stmt.order_by(Invoice.issued_at.desc()).limit(200))).scalars()
    return [InvoiceOut.model_validate(i) for i in rows]


async def _invoice(session, invoice_id: str, lock: bool = False) -> Invoice:
    inv = await session.get(Invoice, invoice_id, with_for_update=lock)
    if inv is None:
        raise NotFound("Invoice not found")
    return inv


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut)
async def get_invoice(invoice_id: str, user: InvoiceReader, session: SessionDep) -> InvoiceOut:
    inv = await _invoice(session, invoice_id)
    await enforce_patient_scope(session, user, inv.patient_id, "invoice")
    audit(session, user, "read", "invoice", inv.id, patient_id=inv.patient_id, purpose="billing")
    await session.commit()
    return InvoiceOut.model_validate(inv)


@router.get("/invoices/{invoice_id}/pdf")
async def invoice_pdf(invoice_id: str, user: InvoiceReader, session: SessionDep) -> Response:
    inv = await _invoice(session, invoice_id)
    await enforce_patient_scope(session, user, inv.patient_id, "invoice")
    if not inv.pdf_path:
        raise NotFound("PDF not available")
    return Response(await load(inv.pdf_path), media_type="application/pdf",
                    headers={"content-disposition": f'inline; filename="{inv.invoice_number}.pdf"'})


@router.post("/invoices/{invoice_id}/payments", response_model=InvoiceOut, status_code=201)
async def record_payment(invoice_id: str, body: PaymentIn, user: Officer, session: SessionDep) -> InvoiceOut:
    inv = await _invoice(session, invoice_id, lock=True)
    if inv.status in ("paid", "void"):
        raise BusinessRuleViolation(f"Invoice is {inv.status}")
    if body.amount > inv.balance + 0.001:
        raise ValidationFailed(f"Payment exceeds the balance of {inv.balance:,.2f}")
    session.add(Payment(invoice_id=inv.id, received_by=user.sub, **body.model_dump()))
    inv.amount_paid = round(inv.amount_paid + body.amount, 2)
    inv.status = "paid" if inv.balance <= 0.001 else "partially_paid"
    publish_event(session, "PaymentReceived", {"invoice_id": inv.id, "patient_id": inv.patient_id,
                                               "amount": body.amount, "method": body.method,
                                               "status": inv.status}, patient_id=inv.patient_id)
    audit(session, user, "create", "payment", inv.id, patient_id=inv.patient_id, purpose="billing")
    await session.commit()
    await session.refresh(inv, ["payments"])
    return InvoiceOut.model_validate(inv)


@router.post("/claims/precheck", response_model=ClaimOut, status_code=201)
async def precheck_claim(body: PrecheckIn, user: Officer, session: SessionDep) -> ClaimOut:
    inv = await _invoice(session, body.invoice_id)
    info = await _patient_info(inv.patient_id, token=user.raw_token)
    insurer, policy = info.get("insurance_provider"), info.get("insurance_number")
    findings = claim_rules.precheck(inv, insurer, policy, body.documents)
    claim = Claim(invoice_id=inv.id, patient_id=inv.patient_id, insurer=insurer, documents=body.documents,
                  findings=findings, ready=not any(f["severity"] == "blocking" for f in findings),
                  claimed_amount=claim_rules.claimable_amount(inv))
    session.add(claim)
    await session.flush()
    publish_event(session, "ClaimPrechecked", {"claim_id": claim.id, "invoice_id": inv.id, "ready": claim.ready,
                                               "blocking": sum(f["severity"] == "blocking" for f in findings)},
                  patient_id=inv.patient_id)
    audit(session, user, "create", "claim", claim.id, patient_id=inv.patient_id, purpose="claim_precheck")
    await session.commit()
    return ClaimOut.model_validate(claim)


@router.get("/claims/{claim_id}", response_model=ClaimOut)
async def get_claim(claim_id: str, _: Officer, session: SessionDep) -> ClaimOut:
    claim = await session.get(Claim, claim_id)
    if claim is None:
        raise NotFound("Claim not found")
    return ClaimOut.model_validate(claim)


@router.post("/claims/{claim_id}/submit", response_model=ClaimOut)
async def submit_claim(claim_id: str, user: Officer, session: SessionDep) -> ClaimOut:
    """L2 action: the billing officer approves submission to the (mock) insurer."""
    claim = await session.get(Claim, claim_id, with_for_update=True)
    if claim is None:
        raise NotFound("Claim not found")
    if claim.status != "prechecked":
        raise BusinessRuleViolation(f"Claim is {claim.status}")
    if not claim.ready:
        raise BusinessRuleViolation("Resolve blocking pre-check findings before submitting", code="CLAIM_NOT_READY")
    decision = mock_insurer_decide(claim)
    claim.status, claim.insurer_reference, claim.insurer_decision = decision
    claim.submitted_at, claim.submitted_by = datetime.now(timezone.utc), user.sub
    audit(session, user, "approve", "claim", claim.id, patient_id=claim.patient_id, purpose="claim_submission")
    await session.commit()
    return ClaimOut.model_validate(claim)


def mock_insurer_decide(claim: Claim) -> tuple[str, str, str]:
    """Mock insurer (case study scope: no real insurer connection)."""
    ref = f"MOCK-{claim.id[:8].upper()}"
    if claim.claimed_amount <= 0:
        return "rejected", ref, "Nothing claimable on this invoice"
    return "submitted", ref, "Received by mock insurer; adjudication pending"


@router.get("/billing/stats", response_model=BillingStats)
async def stats(_: Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE, Role.BILLING))],
                session: SessionDep) -> BillingStats:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    today = (await session.execute(select(Invoice).where(Invoice.issued_at >= since))).scalars().all()
    collected = (await session.execute(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.received_at >= since))).scalar_one()
    outstanding = (await session.execute(select(func.coalesce(func.sum(Invoice.total - Invoice.amount_paid), 0))
                                         .where(Invoice.status.in_(("issued", "partially_paid"))))).scalar_one()
    claims = dict((await session.execute(select(Claim.status, func.count()).group_by(Claim.status))).all())
    return BillingStats(invoices_today=len(today), revenue_today=round(sum(i.total for i in today), 2),
                        collected_today=float(collected), outstanding=round(float(outstanding), 2),
                        by_type={t: sum(1 for i in today if i.type == t) for t in ("opd", "ipd")},
                        claims_by_status=claims)
