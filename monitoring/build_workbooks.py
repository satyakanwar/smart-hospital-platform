"""Generate the six Azure Workbook dashboards (case study section 7.6) and the KQL query pack.

Each workbook has a time-range and a service parameter and is built from saved queries over the
workspace-based Application Insights tables (AppRequests, AppDependencies, AppTraces, AppMetrics,
AppExceptions) plus Azure Monitor platform metrics. Run: python monitoring/build_workbooks.py
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).parent
SVC = "| where '{Service}' == 'All' or AppRoleName == '{Service}'"
M = "AppMetrics | where TimeGenerated {TimeRange} | where Name == '{name}'"


def metric(name: str, by: str, agg: str = "sum(Sum)") -> str:
    return (M.format(TimeRange="{TimeRange}", name=name) +
            f"\n| summarize value = {agg} by {by}, bin(TimeGenerated, {{TimeRange:grain}})")


DASHBOARDS: dict[str, list[tuple[str, str, str]]] = {  # title, query, visualization
    "1-platform-service-health": [
        ("Request rate, failure rate and p95 latency per service",
         f"AppRequests | where TimeGenerated {{TimeRange}} {SVC}\n| summarize requests = count(), failure_rate = round(100.0 * countif(Success == false) / count(), 2), p95_ms = percentile(DurationMs, 95) by AppRoleName\n| order by failure_rate desc", "table"),
        ("Failed requests over time", f"AppRequests | where TimeGenerated {{TimeRange}} {SVC} | where Success == false\n| summarize failures = count() by AppRoleName, bin(TimeGenerated, {{TimeRange:grain}})", "timechart"),
        ("Container restarts (Container Apps system logs)", "ContainerAppSystemLogs_CL | where TimeGenerated {TimeRange} | where Reason_s in ('ContainerRestart', 'BackOff', 'ContainerTerminated')\n| summarize restarts = count() by ContainerAppName_s, bin(TimeGenerated, {TimeRange:grain})", "timechart"),
        ("Replicas and revisions", "ContainerAppSystemLogs_CL | where TimeGenerated {TimeRange} | summarize replicas = dcount(ReplicaName_s), revisions = make_set(RevisionName_s) by ContainerAppName_s", "table"),
        ("Availability tests", "AppAvailabilityResults | where TimeGenerated {TimeRange}\n| summarize availability = round(100.0 * countif(Success == true) / count(), 2) by Name, Location", "table"),
        ("SLO: gateway availability (target 99.5%)", "AppAvailabilityResults | where TimeGenerated > ago(30d)\n| summarize sli = round(100.0 * countif(Success == true) / count(), 3) | extend target = 99.5, met = sli >= 99.5", "table"),
    ],
    "2-api-dependency-performance": [
        ("Slowest operations (p95)", f"AppRequests | where TimeGenerated {{TimeRange}} {SVC}\n| summarize p95_ms = percentile(DurationMs, 95), calls = count() by AppRoleName, Name | top 15 by p95_ms desc", "table"),
        ("Error codes by operation", f"AppTraces | where TimeGenerated {{TimeRange}} {SVC} | where isnotempty(Properties.error_code)\n| summarize count() by AppRoleName, error_code = tostring(Properties.error_code) | order by count_ desc", "table"),
        ("Database query duration", f"AppDependencies | where TimeGenerated {{TimeRange}} {SVC} | where Type in ('postgresql', 'SQL')\n| summarize p95_ms = percentile(DurationMs, 95), calls = count() by AppRoleName, bin(TimeGenerated, {{TimeRange:grain}})", "timechart"),
        ("Outbound dependency failures", f"AppDependencies | where TimeGenerated {{TimeRange}} {SVC} | where Success == false\n| summarize failures = count() by AppRoleName, Target, ResultCode", "table"),
        ("Circuit-breaker events", f"AppTraces | where TimeGenerated {{TimeRange}} {SVC} | where Message in ('circuit.opened', 'circuit.closed')\n| project TimeGenerated, AppRoleName, Message, dependency = tostring(Properties.dependency)", "table"),
        ("SLO: booking requests under 800 ms (target 95%)", "AppRequests | where TimeGenerated > ago(30d) | where Name has 'POST /v1/appointments'\n| summarize sli = round(100.0 * countif(DurationMs < 800) / count(), 2) | extend target = 95.0, met = sli >= 95", "table"),
    ],
    "3-clinical-operations": [
        ("Appointments booked by channel", metric("sh.appointments.booked", "channel = tostring(Properties.channel)"), "timechart"),
        ("No-shows by department", metric("sh.appointments.noshow", "department = tostring(Properties.department)"), "barchart"),
        ("OPD wait time by department (minutes)", M.format(TimeRange="{TimeRange}", name="sh.opd.wait_ms") + "\n| summarize avg_minutes = round(sum(Sum) / sum(ItemCount) / 60000, 1) by department = tostring(Properties.department)", "barchart"),
        ("Lab turnaround by test group (minutes)", M.format(TimeRange="{TimeRange}", name="sh.lab.turnaround_ms") + "\n| summarize avg_minutes = round(sum(Sum) / sum(ItemCount) / 60000, 1) by test_group = tostring(Properties.test_group)", "barchart"),
        ("Critical alerts by status", metric("sh.lab.critical_alerts", "status = tostring(Properties.status)"), "timechart"),
        ("Bed occupancy by ward", M.format(TimeRange="{TimeRange}", name="sh.beds.occupancy_ratio") + "\n| summarize occupancy = round(100 * max(Max), 1) by ward = tostring(Properties.ward), bin(TimeGenerated, {TimeRange:grain})", "timechart"),
        ("Stock alerts by category", metric("sh.pharmacy.stock_low", "category = tostring(Properties.category)"), "barchart"),
    ],
    "4-messaging-workflow": [
        ("Published vs consumed events", "AppMetrics | where TimeGenerated {TimeRange} | where Name in ('sh.events.published', 'sh.events.consumed')\n| summarize events = sum(Sum) by Name, bin(TimeGenerated, {TimeRange:grain})", "timechart"),
        ("Dead-lettered events by type", metric("sh.events.dead_lettered", "event_type = tostring(Properties.event_type)"), "barchart"),
        ("Publish-to-consume latency p95 (ms)", M.format(TimeRange="{TimeRange}", name="sh.events.latency_ms") + "\n| summarize p95_ms = max(Max) by event_type = tostring(Properties.event_type), bin(TimeGenerated, {TimeRange:grain})", "timechart"),
        ("Outbox backlog by service", M.format(TimeRange="{TimeRange}", name="sh.outbox.backlog") + "\n| summarize backlog = max(Max) by service = tostring(Properties.service), bin(TimeGenerated, {TimeRange:grain})", "timechart"),
        ("Service Bus active and dead-letter messages", "AzureMetrics | where TimeGenerated {TimeRange} | where ResourceProvider == 'MICROSOFT.SERVICEBUS'\n| where MetricName in ('ActiveMessages', 'DeadletteredMessages')\n| summarize value = max(Maximum) by MetricName, bin(TimeGenerated, {TimeRange:grain})", "timechart"),
        ("Admission-to-invoice saga progress", "AppTraces | where TimeGenerated {TimeRange} | where Message == 'event.consumed' and tostring(Properties.event_type) in ('PatientAdmitted', 'PatientDischarged', 'InvoiceGenerated')\n| summarize count() by event_type = tostring(Properties.event_type), AppRoleName", "table"),
        ("SLO: events processed without dead-lettering (target 99.9%)", "AppMetrics | where TimeGenerated > ago(7d) | where Name in ('sh.events.consumed', 'sh.events.dead_lettered')\n| summarize consumed = sumif(Sum, Name == 'sh.events.consumed'), dead = sumif(Sum, Name == 'sh.events.dead_lettered')\n| extend sli = round(100.0 * consumed / (consumed + dead), 3), target = 99.9", "table"),
    ],
    "5-agents-llm": [
        ("Runs by agent and status", "AppMetrics | where TimeGenerated {TimeRange} | where Name == 'sh.agent.runs'\n| summarize runs = sum(Sum) by agent = tostring(Properties.agent), status = tostring(Properties.status)", "table"),
        ("Agent duration p50 / p95 (ms)", "AppRequests | where TimeGenerated {TimeRange} | where AppRoleName endswith '-agent'\n| summarize p50 = percentile(DurationMs, 50), p95 = percentile(DurationMs, 95) by AppRoleName", "table"),
        ("Guardrail blocks by rule", metric("sh.agent.guardrail_blocks", "rule = tostring(Properties.rule)"), "barchart"),
        ("Human approvals and waiting time", "AppMetrics | where TimeGenerated {TimeRange} | where Name in ('sh.agent.approvals', 'sh.agent.approval_wait_ms')\n| summarize total = sum(Sum), count = sum(ItemCount) by Name, agent = tostring(Properties.agent), outcome = tostring(Properties.outcome)", "table"),
        ("Tokens per agent per day and estimated cost (USD)", "AppMetrics | where TimeGenerated {TimeRange} | where Name == 'sh.llm.tokens'\n| summarize tokens = sum(Sum) by agent = tostring(Properties.agent), kind = tostring(Properties.kind), bin(TimeGenerated, 1d)\n| extend est_cost_usd = round(iff(kind == 'prompt', tokens * 0.15, tokens * 0.6) / 1000000, 4)", "table"),
        ("Model errors (429, timeout, filter)", metric("sh.llm.errors", "code = tostring(Properties.code)"), "timechart"),
        ("RAG retrieval and tool calls", "AppMetrics | where TimeGenerated {TimeRange} | where Name == 'sh.agent.tool_calls'\n| summarize calls = sum(Sum) by tool = tostring(Properties.tool), status = tostring(Properties.status)", "table"),
        ("SLO: agent requests without system error (target 97%)", "AppMetrics | where TimeGenerated > ago(7d) | where Name == 'sh.agent.runs'\n| summarize ok = sumif(Sum, tostring(Properties.status) != 'failed'), all = sum(Sum) | extend sli = round(100.0 * ok / all, 2), target = 97.0", "table"),
    ],
    "6-security-audit": [
        ("Failed logins and token errors", metric("sh.auth.failures", "reason = tostring(Properties.reason)"), "timechart"),
        ("Forbidden access (403) by role and service", "AppTraces | where TimeGenerated {TimeRange} | where Message == 'access.denied'\n| summarize attempts = count() by user_role = tostring(Properties.user_role), AppRoleName | order by attempts desc", "table"),
        ("Access to restricted records by role", "AppTraces | where TimeGenerated {TimeRange} | where tostring(Properties.audit) == 'True'\n| summarize events = count() by role = tostring(Properties.user_role), resource = tostring(Properties.resource_type), action = Message", "table"),
        ("After-hours access to clinical records (20:00-07:00 IST)", "AppTraces | where TimeGenerated {TimeRange} | where tostring(Properties.audit) == 'True' and tostring(Properties.resource_type) in ('encounter', 'note', 'lab_result', 'summary')\n| extend hour_ist = datetime_part('hour', TimeGenerated + 5h30m) | where hour_ist >= 20 or hour_ist < 7\n| summarize count() by role = tostring(Properties.user_role)", "table"),
        ("Unusual access volume (per role, per hour)", "AppTraces | where TimeGenerated {TimeRange} | where tostring(Properties.audit) == 'True'\n| summarize events = count() by role = tostring(Properties.user_role), bin(TimeGenerated, 1h)", "timechart"),
        ("Audit event volume", "AppTraces | where TimeGenerated {TimeRange} | where tostring(Properties.audit) == 'True' | summarize events = count() by bin(TimeGenerated, {TimeRange:grain})", "timechart"),
    ],
}

TITLES = {"1-platform-service-health": "1. Platform and Service Health", "2-api-dependency-performance": "2. API and Dependency Performance",
          "3-clinical-operations": "3. Clinical Operations", "4-messaging-workflow": "4. Messaging and Workflow",
          "5-agents-llm": "5. Agents and LLM Performance", "6-security-audit": "6. Security and Audit"}


def workbook(key: str) -> dict:
    params = {"type": 9, "content": {"version": "KqlParameterItem/1.0", "parameters": [
        {"id": "t", "version": "KqlParameterItem/1.0", "name": "TimeRange", "type": 4, "isRequired": True,
         "value": {"durationMs": 86400000}, "typeSettings": {"selectableValues": [
             {"durationMs": 3600000}, {"durationMs": 14400000}, {"durationMs": 86400000}, {"durationMs": 604800000}]}},
        {"id": "s", "version": "KqlParameterItem/1.0", "name": "Service", "type": 2, "isRequired": True, "value": "All",
         "query": "AppRequests | where TimeGenerated > ago(7d) | distinct AppRoleName | union (print AppRoleName='All')",
         "queryType": 0, "resourceType": "microsoft.operationalinsights/workspaces"}]}, "name": "parameters"}
    items = [{"type": 1, "content": {"json": f"## {TITLES[key]}\nCityCare Smart Hospital Platform. Telemetry is "
                                              "pseudonymised: no names, contact details or clinical text."}, "name": "title"},
             params]
    for i, (title, query, viz) in enumerate(DASHBOARDS[key]):
        items.append({"type": 3, "name": f"q{i}", "content": {
            "version": "KqlItem/1.0", "query": query, "size": 0, "title": title, "timeContext": {"durationMs": 86400000},
            "timeContextFromParameter": "TimeRange", "queryType": 0, "visualization": viz,
            "resourceType": "microsoft.operationalinsights/workspaces"},
            "customWidth": "50" if viz != "table" or i % 2 else "100"})
    return {"version": "Notebook/1.0", "items": items, "isLocked": False,
            "fallbackResourceIds": ["{workspaceId}"]}


def main() -> None:
    (OUT / "workbooks").mkdir(exist_ok=True)
    for key in DASHBOARDS:
        (OUT / "workbooks" / f"{key}.json").write_text(json.dumps(workbook(key), indent=2))
    pack = ["// CityCare KQL query pack (case study section 7.10 plus our own). Saved in Log Analytics as a query pack.\n"]
    for key, rows in DASHBOARDS.items():
        for title, query, _ in rows:
            q = query.replace("{TimeRange:grain}", "15m").replace("{TimeRange}", "> ago(24h)").replace(
                f" {SVC}", "")
            pack.append(f"// {TITLES[key]} - {title}\n{q}\n")
    (OUT / "queries").mkdir(exist_ok=True)
    (OUT / "queries" / "query-pack.kql").write_text("\n".join(pack))
    print(f"wrote {len(DASHBOARDS)} workbooks and {sum(map(len, DASHBOARDS.values()))} queries")


if __name__ == "__main__":
    main()
