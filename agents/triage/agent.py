"""Triage Assistant Agent (L1). Rule-based red flags run first; then the approved triage protocol suggests
an urgency level and department. It never diagnoses; a nurse makes the decision."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from agent_common.a2a import Skill
from agent_common.base import AgentRequest, AgentResult, BaseAgent, Citation
from agent_common.config import settings
from agent_common.guardrails import EMERGENCY_ADVICE, as_data, red_flags
from agent_common.llm import LLMUnavailable
from agent_common.mcp_client import ToolClient

DISCLAIMER = "This is a suggestion to help staff prioritise, not a diagnosis. A nurse will confirm."
LEVELS = {1: "Immediate", 2: "Urgent (within 30 minutes)", 3: "Soon (within 2 hours)", 4: "Routine"}
DEPT_NAMES = {"GMED": "General Medicine", "DERM": "Dermatology", "CARD": "Cardiology", "ORTH": "Orthopaedics",
              "PAED": "Paediatrics", "ENT": "ENT", "OBGY": "Obstetrics and Gynaecology", "EMER": "Emergency"}


@lru_cache
def protocol_rules() -> list[dict]:
    text = (Path(settings.knowledge_dir) / "triage_protocol.md").read_text()
    block = re.search(r"```yaml\n(.*?)```", text, re.S).group(1)
    return yaml.safe_load(block)["rules"]


class TriageReasons(BaseModel):
    reasons: list[str] = Field(description="Short factual reasons based only on the symptoms and the protocol notes")


def vitals_adjustment(v: dict | None) -> tuple[int | None, list[str], list[dict]]:
    """Returns (urgency cap, reasons, red flags) from the latest vitals."""
    if not v:
        return None, [], []
    reasons, flags, level = [], [], None
    if v.get("spo2") is not None and v["spo2"] < 92:
        flags.append({"rule": "low_oxygen", "reason": f"Oxygen saturation {v['spo2']}% is below 92%."})
    if v.get("bp_systolic") is not None and v["bp_systolic"] < 90:
        flags.append({"rule": "low_bp", "reason": f"Systolic blood pressure {v['bp_systolic']} is below 90."})
    if v.get("pulse_bpm") is not None and v["pulse_bpm"] > 120:
        level = 2
        reasons.append(f"Pulse {v['pulse_bpm']} is above 120.")
    if v.get("temperature_c") is not None and v["temperature_c"] >= 39.5:
        level = min(level or 3, 3)
        reasons.append(f"Temperature {v['temperature_c']} C is 39.5 or higher.")
    return level, reasons, flags


class TriageAgent(BaseAgent):
    name, title, autonomy, patient_facing = "triage", "Triage Assistant Agent", "L1", True
    description = "Collects symptoms, suggests urgency and department from the approved protocol, escalates red flags."
    skills = [Skill(id="triage", name="Symptom triage", description="Urgency and department suggestion; red-flag "
                                                                     "escalation; never a diagnosis")]

    async def handle(self, req: AgentRequest, tools: ToolClient) -> AgentResult:
        text = req.text or req.params.get("symptoms", "")
        vitals = None
        if req.params.get("patient_id") and req.caller.role in ("nurse", "doctor"):
            rows = await tools.call("emr.get_patient_vitals", patient_id=req.params["patient_id"], limit=1)
            vitals = rows[0] if rows else None
        flags = red_flags(text)
        cap, vreasons, vflags = vitals_adjustment(vitals)
        flags += vflags
        protocol = Citation(source="triage_protocol.md#Urgency levels", title="CityCare Outpatient Triage Protocol")
        if flags:
            return AgentResult(agent=self.name, status="escalated", citations=[protocol],
                               message=f"{EMERGENCY_ADVICE}\n{DISCLAIMER}",
                               data={"urgency": 1, "urgency_label": LEVELS[1], "department": "EMER",
                                     "red_flags": flags, "escalate_to": "nurse"})
        t = text.lower()
        matches = [r for r in protocol_rules() if any(re.search(rf"\b{re.escape(k)}", t) for k in r["keywords"])]
        if not matches:
            return AgentResult(agent=self.name, status="needs_input", citations=[protocol],
                               message="Could you describe the main symptom, when it started, and anything that "
                                       "makes it better or worse? " + DISCLAIMER)
        best = min(matches, key=lambda r: r["urgency"])
        urgency = min(best["urgency"], cap) if cap else best["urgency"]
        if re.search(r"\b([4-9]|[1-9]\d)\s*days?\b", t) and "fever" in t:
            urgency = min(urgency, 3)
        reasons = [best["note"], *vreasons]
        used_llm = False
        if self.llm.available:
            try:
                out = await self.llm.structured(
                    TriageReasons, "You list short factual reasons for a triage suggestion. Use only the symptoms "
                                   "and protocol notes. Never name a disease or a medicine.",
                    f"{as_data('symptoms', self.masked(text))}\nProtocol note: {best['note']}")
                reasons, used_llm = out.reasons[:4] + vreasons, True
            except LLMUnavailable:
                pass
        dept = best["department"]
        return AgentResult(
            agent=self.name, llm_used=used_llm,
            citations=[protocol, Citation(source="triage_protocol.md#Symptom rules", title="Symptom rules",
                                          snippet=best["note"])],
            data={"urgency": urgency, "urgency_label": LEVELS[urgency], "department": dept,
                  "department_name": DEPT_NAMES.get(dept, dept), "reasons": reasons},
            message=f"Suggested urgency: {LEVELS[urgency]}. Suggested department: {DEPT_NAMES.get(dept, dept)}.\n"
                    f"Why: {'; '.join(reasons)}\n{DISCLAIMER}")
