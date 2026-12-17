"""Custom metric catalogue (case study section 7.3). Dimensions are low-cardinality only."""
from __future__ import annotations

from functools import lru_cache

from opentelemetry import metrics


@lru_cache
def _meter():
    return metrics.get_meter("smarthospital")


def _counter(name: str, desc: str):
    return _meter().create_counter(name, description=desc)


def _histogram(name: str, desc: str, unit: str = "ms"):
    return _meter().create_histogram(name, description=desc, unit=unit)


class M:
    """Lazy accessors so instruments bind to whatever meter provider is configured at start-up."""

    @staticmethod
    @lru_cache
    def appointments_booked():
        return _counter("sh.appointments.booked", "Appointments booked by channel and department")

    @staticmethod
    @lru_cache
    def appointments_noshow():
        return _counter("sh.appointments.noshow", "No-shows by department")

    @staticmethod
    @lru_cache
    def opd_wait_ms():
        return _histogram("sh.opd.wait_ms", "Check-in to consultation start")

    @staticmethod
    @lru_cache
    def lab_turnaround_ms():
        return _histogram("sh.lab.turnaround_ms", "Lab order to result")

    @staticmethod
    @lru_cache
    def lab_critical_alerts():
        return _counter("sh.lab.critical_alerts", "Critical value alerts by status")

    @staticmethod
    @lru_cache
    def prescriptions_issued():
        return _counter("sh.prescriptions.issued", "Prescriptions issued")

    @staticmethod
    @lru_cache
    def pharmacy_stock_low():
        return _counter("sh.pharmacy.stock_low", "Stock below reorder level")

    @staticmethod
    @lru_cache
    def beds_occupancy_ratio():
        return _meter().create_gauge("sh.beds.occupancy_ratio", description="Bed occupancy by ward")

    @staticmethod
    @lru_cache
    def invoices_generated():
        return _counter("sh.invoices.generated", "Invoices by type")

    @staticmethod
    @lru_cache
    def events_published():
        return _counter("sh.events.published", "Events published")

    @staticmethod
    @lru_cache
    def events_consumed():
        return _counter("sh.events.consumed", "Events consumed")

    @staticmethod
    @lru_cache
    def events_dead_lettered():
        return _counter("sh.events.dead_lettered", "Events dead-lettered")

    @staticmethod
    @lru_cache
    def events_latency_ms():
        return _histogram("sh.events.latency_ms", "Publish to consume latency")

    @staticmethod
    @lru_cache
    def outbox_backlog():
        return _meter().create_gauge("sh.outbox.backlog", description="Unsent outbox rows")

    @staticmethod
    @lru_cache
    def approvals_pending_age_s():
        return _meter().create_gauge("sh.agent.approvals_pending_age_s",
                                     description="Age of the oldest pending human approval, seconds")

    @staticmethod
    @lru_cache
    def agent_runs():
        return _counter("sh.agent.runs", "Agent runs by agent and status")

    @staticmethod
    @lru_cache
    def agent_duration_ms():
        return _histogram("sh.agent.duration_ms", "Agent response time")

    @staticmethod
    @lru_cache
    def agent_guardrail_blocks():
        return _counter("sh.agent.guardrail_blocks", "Guardrail blocks by agent and rule")

    @staticmethod
    @lru_cache
    def agent_approvals():
        return _counter("sh.agent.approvals", "Human approvals by outcome")

    @staticmethod
    @lru_cache
    def agent_approval_wait_ms():
        return _histogram("sh.agent.approval_wait_ms", "Wait for a human approval")

    @staticmethod
    @lru_cache
    def agent_tool_calls():
        return _counter("sh.agent.tool_calls", "MCP tool calls by agent, tool and status")

    @staticmethod
    @lru_cache
    def llm_tokens():
        return _counter("sh.llm.tokens", "Tokens by deployment, kind and agent")

    @staticmethod
    @lru_cache
    def llm_errors():
        return _counter("sh.llm.errors", "Model errors by code")

    @staticmethod
    @lru_cache
    def auth_failures():
        return _counter("sh.auth.failures", "Authentication and authorisation failures")
