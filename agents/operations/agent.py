"""Operations Agent (L1, advisory): parallel fan-out over operational metrics; every figure in the brief
names the query it came from. No patient content is ever requested."""
from __future__ import annotations

import asyncio
from datetime import datetime

from pydantic import BaseModel

from agent_common.a2a import Skill
from agent_common.base import AgentRequest, AgentResult, BaseAgent
from agent_common.guardrails import as_data
from agent_common.llm import LLMUnavailable
from agent_common.mcp_client import ToolClient
from agent_common.textutil import TZ

TARGETS = {"occupancy_surge": 0.85, "avg_wait_minutes": 30, "no_show_rate": 0.2, "lab_tat_minutes": 120}
SOURCES = {"occupancy": "operations.get_occupancy (GET /bed/v1/occupancy)",
           "appointments": "operations.get_appointment_stats (GET /appointment/v1/appointments/stats)",
           "lab": "operations.get_lab_stats (GET /lab/v1/lab/stats)",
           "pharmacy": "operations.get_pharmacy_stats (GET /pharmacy/v1/pharmacy/stats)",
           "billing": "operations.get_billing_stats (GET /billing/v1/billing/stats)",
           "messaging": "operations.get_messaging_health (GET /<service>/v1/ops/messaging)"}


class Narrative(BaseModel):
    headline: str


class OperationsAgent(BaseAgent):
    name, title, autonomy = "operations", "Operations Agent", "L1"
    description = "Daily operations brief and surge warnings from live metrics."
    skills = [Skill(id="daily_brief", name="Daily operations brief", description="Occupancy, waits, no-shows, "
                                                                                   "lab turnaround, stock")]

    async def handle(self, req: AgentRequest, tools: ToolClient) -> AgentResult:
        names = ["occupancy", "appointments", "lab", "pharmacy", "billing", "messaging"]
        calls = [tools.call("operations.get_occupancy"), tools.call("operations.get_appointment_stats"),
                 tools.call("operations.get_lab_stats"), tools.call("operations.get_pharmacy_stats"),
                 tools.call("operations.get_billing_stats"), tools.call("operations.get_messaging_health")]
        raw = await asyncio.gather(*calls, return_exceptions=True)
        m = {n: (None if isinstance(r, Exception) else r) for n, r in zip(names, raw)}
        figures, warnings = [], []

        def fig(label, value, src):
            figures.append({"label": label, "value": value, "source": SOURCES[src]})

        if occ := m["occupancy"]:
            fig("Bed occupancy", f"{occ['occupancy_ratio']:.0%} ({occ['occupied']}/{occ['total_beds']})", "occupancy")
            for w in occ["wards"]:
                if w["occupancy_ratio"] >= TARGETS["occupancy_surge"]:
                    warnings.append(f"Surge: {w['ward_name']} at {w['occupancy_ratio']:.0%} occupancy "
                                    f"({w['available']} beds free). Consider opening overflow beds and "
                                    f"prioritising discharges.")
        if ap := m["appointments"]:
            fig("Appointments today", ap["total"], "appointments")
            fig("Patients waiting now", ap["waiting_now"], "appointments")
            fig("No-show rate", f"{ap['no_show_rate']:.0%}", "appointments")
            if ap["avg_wait_minutes"] is not None:
                fig("Average OPD wait", f"{ap['avg_wait_minutes']} min", "appointments")
                if ap["avg_wait_minutes"] > TARGETS["avg_wait_minutes"]:
                    warnings.append(f"OPD waits average {ap['avg_wait_minutes']} min (target "
                                    f"{TARGETS['avg_wait_minutes']}). Consider an extra clinician in the busiest "
                                    f"department.")
            if ap["no_show_rate"] > TARGETS["no_show_rate"]:
                warnings.append(f"No-show rate {ap['no_show_rate']:.0%} is above {TARGETS['no_show_rate']:.0%}; "
                                f"check reminder delivery.")
        if lab := m["lab"]:
            fig("Lab orders pending", lab["pending"], "lab")
            if lab["avg_turnaround_minutes"] is not None:
                fig("Average lab turnaround", f"{lab['avg_turnaround_minutes']} min", "lab")
            late = lab["critical_alerts"].get("late", 0)
            fig("Critical alerts not acknowledged in time", late, "lab")
            if late:
                warnings.append(f"{late} critical lab alert(s) were not acknowledged in time; inform the "
                                f"clinical lead.")
        if ph := m["pharmacy"]:
            fig("Prescriptions awaiting verification", ph["pending_verification"], "pharmacy")
            fig("Drugs at or below reorder level", len(ph["low_stock"]), "pharmacy")
            if ph["low_stock"]:
                warnings.append("Low stock: " + ", ".join(f"{s['name']} ({s['on_hand']})" for s in ph["low_stock"][:5]))
        if bi := m["billing"]:
            fig("Invoices issued (24 h)", bi["invoices_today"], "billing")
            fig("Outstanding balance", f"INR {bi['outstanding']:,.0f}", "billing")
        if msg := m["messaging"]:
            dead = sum(s.get("dead_lettered", 0) for v in msg.values() if isinstance(v, dict)
                       for s in v.get("subscriptions", []))
            fig("Dead-lettered events", dead, "messaging")
            if dead:
                warnings.append(f"{dead} event(s) are dead-lettered; follow the runbook to inspect and replay.")
        unavailable = [n for n in names if m[n] is None]
        headline, used = f"{len(warnings)} item(s) need attention.", False
        if self.llm.available:
            try:
                out = await self.llm.structured(Narrative, "Write one sentence summarising these hospital "
                                                           "operations warnings for an administrator. Use only the "
                                                           "figures given.", as_data("warnings", "\n".join(warnings)))
                headline, used = out.headline, True
            except LLMUnavailable:
                pass
        stamp = datetime.now(TZ).strftime("%d %b %Y %H:%M")
        text = (f"Operations brief, {stamp}. {headline}\n" + "\n".join(f"- {f['label']}: {f['value']}"
                                                                      for f in figures) +
                ("\nWarnings:\n" + "\n".join(f"- {w}" for w in warnings) if warnings else "\nNo surge warnings.") +
                (f"\nData unavailable: {', '.join(unavailable)}." if unavailable else ""))
        return AgentResult(agent=self.name, message=text, llm_used=used,
                           data={"figures": figures, "warnings": warnings, "unavailable": unavailable})
