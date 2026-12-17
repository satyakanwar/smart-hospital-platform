"""Billing and Insurance Agent: plain-language bill explanations that match the invoice exactly, and claim
pre-checks; claim submission is L2 (the billing officer approves)."""
from __future__ import annotations

import re

from pydantic import BaseModel

from agent_common.a2a import Skill
from agent_common.base import AgentRequest, AgentResult, BaseAgent, Citation, ProposedAction
from agent_common.guardrails import as_data
from agent_common.llm import LLMUnavailable
from agent_common.mcp_client import ToolClient


class Explanation(BaseModel):
    text: str


def numbers_match_invoice(text: str, inv: dict) -> bool:
    """Every money amount in the explanation must be an amount on the invoice."""
    allowed = {round(x, 2) for x in [inv["subtotal"], inv["total"], inv["tax"], inv["discount"], inv["amount_paid"],
                                     inv["balance"]] + [line["amount"] for line in inv["lines"]] +
               [line["unit_price"] for line in inv["lines"]]}
    found = [float(n.replace(",", "")) for n in re.findall(r"(?:INR|Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)", text)]
    return all(round(f, 2) in allowed for f in found)


def template_explanation(inv: dict) -> str:
    groups: dict[str, float] = {}
    for line in inv["lines"]:
        groups[line["category"]] = groups.get(line["category"], 0) + line["amount"]
    label = {"consultation": "Doctor consultation", "lab": "Laboratory tests", "pharmacy": "Medicines",
             "bed": "Room and bed charges", "procedure": "Procedures"}
    parts = [f"- {label.get(k, k.title())}: INR {v:,.2f}" for k, v in groups.items()]
    covered = [line for line in inv["lines"] if not line["insurance_covered"]]
    note = ("\nNot usually covered by insurance: " + ", ".join(f"{c['description']} (INR {c['amount']:,.2f})"
                                                                for c in covered)) if covered else ""
    return (f"Invoice {inv['invoice_number']} ({inv['type'].upper()}) totals INR {inv['total']:,.2f}:\n" +
            "\n".join(parts) + f"\nPaid so far: INR {inv['amount_paid']:,.2f}. Balance: INR {inv['balance']:,.2f}." + note)


class BillingInsuranceAgent(BaseAgent):
    name, title, autonomy, patient_facing = "billing_insurance", "Billing and Insurance Agent", "L2", True
    description = "Explains invoices, pre-checks insurance claims and prepares claim submission for approval."
    skills = [Skill(id="explain_invoice", name="Explain a bill", description="Matches the invoice exactly"),
              Skill(id="claim_precheck", name="Claim pre-check", description="Missing documents and coding issues")]

    async def handle(self, req: AgentRequest, tools: ToolClient) -> AgentResult:
        if req.intent == "claim_precheck":
            return await self._precheck(req, tools)
        invoice_id = req.params.get("invoice_id")
        if not invoice_id:
            invs = await tools.call("billing.list_invoices")
            if not invs:
                return AgentResult(agent=self.name, message="I couldn't find any invoices for you.")
            invoice_id = invs[0]["id"]
        inv = await tools.call("billing.get_invoice", invoice_id=invoice_id)
        text, used = template_explanation(inv), False
        if self.llm.available:
            try:
                out = await self.llm.structured(
                    Explanation, "Explain this hospital invoice in plain language in under 100 words. Use ONLY the "
                                 "amounts given, written as INR <amount>. Do not add amounts.",
                    as_data("invoice", text))
                if numbers_match_invoice(out.text, inv):
                    text, used = out.text, True
            except LLMUnavailable:
                pass
        return AgentResult(agent=self.name, message=text, llm_used=used,
                           data={"invoice_id": inv["id"], "total": inv["total"], "balance": inv["balance"]})

    async def _precheck(self, req: AgentRequest, tools: ToolClient) -> AgentResult:
        claim = await tools.call("billing.precheck_claim", invoice_id=req.params["invoice_id"],
                                 documents=req.params.get("documents", []))
        cites = [Citation(source=h["source"], title=h["title"], snippet=h["text"][:160])
                 for h in self.kb.search("documents required inpatient outpatient claims pre-authorisation",
                                         role=req.caller.role, k=2, doc_type="insurance_rules")]
        blocking = [f for f in claim["findings"] if f["severity"] == "blocking"]
        warnings = [f for f in claim["findings"] if f["severity"] != "blocking"]
        lines = [f"- {f['message']}" for f in blocking + warnings]
        if blocking:
            return AgentResult(agent=self.name, citations=cites, data={"claim": claim},
                               message=f"Claim pre-check found {len(blocking)} item(s) to resolve before "
                                       f"submission:\n" + "\n".join(lines))
        action = ProposedAction(kind="claim_submission", approver_role="billing_officer",
                                summary=f"Submit claim {claim['id'][:8]} for INR {claim['claimed_amount']:,.2f} "
                                        f"to {claim['insurer']}",
                                steps=[{"tool": "billing.submit_claim", "args": {"claim_id": claim["id"]}}])
        return AgentResult(agent=self.name, status="needs_approval", proposed_action=action, citations=cites,
                           data={"claim": claim},
                           message="The claim passed the pre-check" + (" with notes:\n" + "\n".join(lines)
                                                                        if lines else ".") +
                                   " Submission is waiting for billing officer approval.")
