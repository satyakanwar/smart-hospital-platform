"""Deterministic medication-safety checks: allergies, interactions, dose rules and stock.
The Pharmacy Safety Agent calls these through MCP and adds knowledge-base citations; the
pharmacist always makes the decision (L1)."""
from __future__ import annotations

from itertools import combinations

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Drug, DrugInteraction


def _terms(d: Drug) -> set[str]:
    return {d.generic_name.lower(), d.drug_class.lower(), d.name.lower()}


async def check_items(session: AsyncSession, items: list[dict], allergies: list[dict] | None) -> list[dict]:
    codes = [i["drug_code"] for i in items]
    drugs = {d.code: d for d in (await session.execute(select(Drug).where(Drug.code.in_(codes)))).scalars()}
    warnings: list[dict] = []
    for item in items:
        d = drugs.get(item["drug_code"])
        if d is None:
            warnings.append({"type": "unknown_drug", "severity": "major", "drug_code": item["drug_code"],
                             "message": "Drug is not in the hospital formulary", "source": "formulary"})
            continue
        # allergy
        for a in allergies or []:
            substance = a["substance"].lower()
            if any(substance in t or t in substance for t in _terms(d)):
                warnings.append({"type": "allergy", "severity": "major", "drug_code": d.code,
                                 "message": f"Recorded allergy to {a['substance']} ({a.get('severity', 'unknown')}) "
                                            f"matches {d.generic_name} ({d.drug_class})",
                                 "source": "EMR allergy record"})
        # dose
        daily = float(item.get("dose_amount", 0)) * int(item.get("frequency_per_day", 1))
        if d.max_daily_dose and daily > d.max_daily_dose:
            warnings.append({"type": "dose", "severity": "major", "drug_code": d.code,
                             "message": f"Daily dose {daily:g} {d.dose_unit} exceeds configured maximum "
                                        f"{d.max_daily_dose:g} {d.dose_unit}",
                             "source": "Hospital dose rules (formulary)"})
        # stock
        if d.on_hand < int(item.get("quantity", 0)):
            warnings.append({"type": "stock", "severity": "moderate", "drug_code": d.code,
                             "message": f"Only {d.on_hand} in stock for {item.get('quantity')} requested",
                             "source": "Pharmacy inventory"})
    # interactions between prescribed items
    known = [drugs[c] for c in codes if c in drugs]
    for a, b in combinations(known, 2):
        rows = (await session.execute(select(DrugInteraction).where(or_(
            DrugInteraction.drug_a.in_(_terms(a)) & DrugInteraction.drug_b.in_(_terms(b)),
            DrugInteraction.drug_a.in_(_terms(b)) & DrugInteraction.drug_b.in_(_terms(a)))))).scalars().all()
        for r in rows:
            warnings.append({"type": "interaction", "severity": r.severity, "drug_code": f"{a.code}+{b.code}",
                             "message": r.description, "source": r.source})
    return warnings
