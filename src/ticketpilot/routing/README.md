# `ticketpilot.routing`

**Reserved for phase 3 (M2); no code yet.**

Configured label → team routing that consumes `M1Output`. The default mode is `suggest_only`. Automatic assignment requires G1 evidence that Chatwoot offers an atomic conditional write; read-then-write is not a no-override guarantee.

Spec: [docs/architecture.md §5](../../../docs/architecture.md), `configs/routing.yaml` in [docs/interfaces.md §2](../../../docs/interfaces.md). Task: G1.
