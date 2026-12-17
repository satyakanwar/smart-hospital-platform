# ADR 001: Database per service

**Status:** accepted

**Context.** Ten services with different change rates and data sensitivity (EMR vs tariffs).

**Decision.** Each service owns one PostgreSQL database and a login role that can reach only that database.
Other services get data through APIs or events, never through shared tables. In Azure all databases live on one
Flexible Server to control cost; moving a database to its own server needs no code change.

**Consequences.** Cross-service views (an invoice with lab items) are built from events into the owner's
tables. Reporting across services uses telemetry and per-service stats APIs, not SQL joins.
