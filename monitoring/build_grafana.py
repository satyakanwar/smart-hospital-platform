"""Generate the six local Grafana dashboards (same structure as the Azure Workbooks) from Prometheus metrics
exported by the OpenTelemetry Collector. Run: python monitoring/build_grafana.py
Metric names follow the collector's Prometheus naming: dots become underscores, counters get _total and
histograms get a unit suffix, so histogram selectors use a name regex.
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).parent / "grafana" / "dashboards"
R = "$__rate_interval"


def hist_p(metric: str, q: float, by: str) -> str:
    return (f'histogram_quantile({q}, sum by (le, {by}) (rate({{__name__=~"{metric}.*_bucket", '
            f'service_name=~"$service"}}[{R}])))')


HTTP = '{__name__=~"http_server_(request_)?duration.*_bucket", service_name=~"$service"}'
HTTP_COUNT = '{__name__=~"http_server_(request_)?duration.*_count", service_name=~"$service"'

DASHBOARDS = {
    "platform-service-health": ("1. Platform and Service Health", [
        ("Requests per second by service", f"sum by (service_name) (rate({HTTP_COUNT}}}[{R}]))", "timeseries"),
        ("5xx rate by service (%)", f'100 * sum by (service_name) (rate({HTTP_COUNT}, http_status_code=~"5..|"}}[{R}])) / '
         f"clamp_min(sum by (service_name) (rate({HTTP_COUNT}}}[{R}])), 1e-9)", "timeseries"),
        ("p95 latency by service (ms)", f"histogram_quantile(0.95, sum by (le, service_name) (rate({HTTP}[{R}])))", "timeseries"),
        ("Targets up", 'up{job="otel-collector"}', "stat"),
    ]),
    "api-dependency-performance": ("2. API and Dependency Performance", [
        ("p95 latency by route (ms)", f"topk(10, histogram_quantile(0.95, sum by (le, service_name, http_route) (rate({HTTP}[{R}]))))", "timeseries"),
        ("Outbound HTTP p95 (ms)", f'histogram_quantile(0.95, sum by (le, service_name) (rate({{__name__=~"http_client_(request_)?duration.*_bucket", service_name=~"$service"}}[{R}])))', "timeseries"),
        ("DB pool connections in use", '{__name__=~"db_client_connections_usage.*", service_name=~"$service"}', "timeseries"),
        ("Booking requests under 800 ms (SLO 95%)",
         f'100 * sum(rate({{__name__=~"http_server_(request_)?duration.*_bucket", service_name="appointment-service", le=~"(750|1000|0.75|1|1.0)"}}[1h])) / '
         f'clamp_min(sum(rate({{__name__=~"http_server_(request_)?duration.*_count", service_name="appointment-service"}}[1h])), 1e-9)', "stat"),
    ]),
    "clinical-operations": ("3. Clinical Operations", [
        ("Appointments booked by channel", f"sum by (channel) (increase(sh_appointments_booked_total[$__range]))", "barchart"),
        ("No-shows by department", f"sum by (department) (increase(sh_appointments_noshow_total[$__range]))", "barchart"),
        ("OPD wait p50 by department (min)", hist_p("sh_opd_wait_ms", 0.5, "department") + " / 60000", "timeseries"),
        ("Lab turnaround p90 by test group (min)", hist_p("sh_lab_turnaround_ms", 0.9, "test_group") + " / 60000", "timeseries"),
        ("Critical alerts by status", "sum by (status) (increase(sh_lab_critical_alerts_total[$__range]))", "barchart"),
        ("Bed occupancy by ward (%)", "100 * max by (ward) (sh_beds_occupancy_ratio)", "bargauge"),
        ("Low-stock alerts by category", "sum by (category) (increase(sh_pharmacy_stock_low_total[$__range]))", "barchart"),
    ]),
    "messaging-workflow": ("4. Messaging and Workflow", [
        ("Events published / consumed per second", f"sum by (event_type) (rate(sh_events_published_total[{R}]))", "timeseries"),
        ("Dead-lettered events", "sum by (event_type, subscriber) (increase(sh_events_dead_lettered_total[$__range]))", "barchart"),
        ("Publish-to-consume p95 (ms)", hist_p("sh_events_latency_ms", 0.95, "event_type"), "timeseries"),
        ("Outbox backlog by service", "max by (service) (sh_outbox_backlog)", "timeseries"),
    ]),
    "agents-llm": ("5. Agents and LLM Performance", [
        ("Runs by agent and status", "sum by (agent, status) (increase(sh_agent_runs_total[$__range]))", "barchart"),
        ("Agent p95 duration (ms)", hist_p("sh_agent_duration_ms", 0.95, "agent"), "timeseries"),
        ("Guardrail blocks by rule", "sum by (rule) (increase(sh_agent_guardrail_blocks_total[$__range]))", "barchart"),
        ("Approvals by outcome", "sum by (agent, outcome) (increase(sh_agent_approvals_total[$__range]))", "barchart"),
        ("Oldest pending approval (s)", "max(sh_agent_approvals_pending_age_s)", "stat"),
        ("Tokens by agent", "sum by (agent, kind) (increase(sh_llm_tokens_total[$__range]))", "barchart"),
        ("Model errors by code", "sum by (code) (increase(sh_llm_errors_total[$__range]))", "barchart"),
        ("Tool calls by tool and status", "sum by (tool, status) (increase(sh_agent_tool_calls_total[$__range]))", "table"),
    ]),
    "security-audit": ("6. Security and Audit", [
        ("Auth failures by reason", f"sum by (reason) (rate(sh_auth_failures_total[{R}]))", "timeseries"),
        ("Auth failures in range", "sum(increase(sh_auth_failures_total[$__range]))", "stat"),
        ("403 responses by service", f'sum by (service_name) (increase({HTTP_COUNT}, http_status_code="403"}}[$__range]))', "barchart"),
        ("Audit trail", "Locally, audit records live in each service's append-only `audit_log` table and in the "
         "JSON logs (`audit: true`). In Azure they are in Log Analytics; see workbook 6 and runbook RB-08.", "text"),
    ]),
}


def panel(i: int, title: str, expr: str, kind: str) -> dict:
    w = 24 if kind == "table" else 12
    p = {"id": i + 1, "title": title, "type": kind, "datasource": {"type": "prometheus", "uid": "prom"},
         "gridPos": {"h": 8, "w": w, "x": (i % 2) * 12 if w == 12 else 0, "y": (i // 2) * 8},
         "targets": [{"refId": "A", "expr": expr, "legendFormat": "__auto"}],
         "fieldConfig": {"defaults": {}, "overrides": []}, "options": {}}
    if kind == "text":
        p.pop("targets")
        p.pop("datasource")
        p["options"] = {"mode": "markdown", "content": expr}
    return p


def dashboard(uid: str, title: str, panels: list) -> dict:
    return {
        "uid": f"citycare-{uid}", "title": f"CityCare {title}", "schemaVersion": 39, "version": 1,
        "time": {"from": "now-6h", "to": "now"}, "refresh": "30s", "tags": ["citycare"],
        "templating": {"list": [{
            "name": "service", "label": "Service", "type": "query", "datasource": {"type": "prometheus", "uid": "prom"},
            "query": "label_values(service_name)", "includeAll": True, "allValue": ".*", "multi": True,
            "current": {"text": "All", "value": "$__all"}, "refresh": 2}]},
        "panels": [panel(i, *p) for i, p in enumerate(panels)],
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for uid, (title, panels) in DASHBOARDS.items():
        (OUT / f"{uid}.json").write_text(json.dumps(dashboard(uid, title, panels), indent=2) + "\n")
    print(f"wrote {len(DASHBOARDS)} Grafana dashboards to {OUT}")


if __name__ == "__main__":
    main()
