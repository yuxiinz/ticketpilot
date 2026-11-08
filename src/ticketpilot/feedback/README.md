# `ticketpilot.feedback`

Webhook intake (S3) and the two feedback paths.

- **Intake:** verify the HMAC signature on the raw body bytes before parsing; timestamp window; delivery de-duplication; commit the event and its required work before acknowledging; leased Postgres worker queue with bounded retries.
- **Path A (observed):** finalized conversation revisions with exact-prefix decision evidence. Missing or removed labels are unknown, never automatic negatives, and final labels never backfill earlier prefixes.
- **Path B (inferred):** suggestion outcomes linked by time window, with confidence. Inferred rows are never ground truth.

Spec: [docs/architecture.md F3](../../../docs/architecture.md), [docs/interfaces.md §4](../../../docs/interfaces.md). Tasks: E4, E5, E6.
