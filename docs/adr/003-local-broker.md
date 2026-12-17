# ADR 003: Local PostgreSQL broker behind the same interface as Service Bus

**Status:** accepted

**Context.** Developers and CI need the full event flow without Azure credentials; the Service Bus emulator needs
Docker and a SQL Server container.

**Decision.** `sh_common.messaging.Broker` has three implementations: `PgBroker` (topic fan-out from
`events/topology.yaml`, peek-lock, delivery count, dead-lettering, duplicate detection, redrive),
`ServiceBusBroker` (Azure or the emulator, managed identity or connection string) and `NullBroker`.
`MESSAGING_BACKEND` selects one. Service Bus topics and SQL-filtered subscriptions are generated from the same
topology file, so both backends route identically.

**Consequences.** The PG broker is for development and tests only; it is not a production message bus.
