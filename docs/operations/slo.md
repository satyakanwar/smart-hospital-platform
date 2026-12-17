# Service level objectives

SLOs are measured from telemetry, shown on the dashboards and backed by burn-rate alerts. The error budget
is what is left of each target over the window; when a budget is spent, feature releases to that area pause
and reliability work takes priority.

| # | SLO | SLI (how it is measured) | Target | Window | Dashboard | Alert |
|---|---|---|---|---|---|---|
| 1 | Platform availability | Gateway requests that are not 5xx ÷ all gateway requests; plus availability test from 3 regions | 99.5% | 30 days | 1, Workbook query "SLO: gateway availability" | `slo-availability-fast-burn` (14.4× burn, 1 h), `gateway-availability` |
| 2 | Booking latency | `POST /v1/appointments` answered in under 800 ms ÷ all booking requests | 95% | 30 days | 2 | `appointment-latency` |
| 3 | Critical lab notification | Critical results acknowledged within 15 minutes ÷ critical results | 99% | 30 days | 3 | `critical-lab-unacknowledged` (pages) |
| 4 | Event processing | Events consumed without dead-lettering ÷ events consumed | 99.9% | 7 days | 4 | `dead-letter-growth`, `servicebus-deadletters` |
| 5 | Event freshness | Publish-to-consume p95 | < 5 s | 7 days | 4 | `outbox-backlog` |
| 6 | Agent reliability | Agent runs not ending in system failure ÷ agent runs (guardrail refusals and escalations count as success) | 97% | 7 days | 5 | `agent-failures` |
| 7 | Human approval turnaround | Approvals decided within 30 minutes | 90% | 7 days | 5 | `approval-queue-age` |

Error budget for SLO 1: 0.5% of 30 days = 3 h 36 min of full outage, or proportionally more partial failure.

## How the numbers were chosen

- 99.5% availability suits a single-region, consumption-plan deployment for a demo hospital. A production
  rollout would target 99.9% with zone-redundant PostgreSQL and Service Bus Premium.
- 800 ms booking latency comes from the case study's performance requirement for interactive actions.
- The 15-minute critical-result window comes from the hospital's critical value policy (knowledge base
  document `lab_critical_values.md`).
