# ADR 002: Transactional outbox and idempotent consumers

**Status:** accepted

**Context.** A booking must not exist without its AppointmentBooked event, and a redelivered event must not
bill a patient twice.

**Decision.** Services write events to an `outbox` table in the same transaction as the business change; a relay
publishes them and marks them sent. Consumers record each processed `event_id` in `processed_events` in the same
transaction as their side effects; repeats are skipped. Handlers also use natural idempotency keys (for example a
charge keyed by `event_id:item`).

**Consequences.** Delivery is at-least-once with exactly-once effects. Ordering is per subscription, not global;
a handler that finds its data not there yet fails, and the retry with back-off processes it later.
