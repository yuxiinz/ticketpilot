# `ticketpilot.sim`

**Reserved for phase 2; no code yet.**

Replay driver and simulated agents for pipeline tests. Only simulation-pool threads are replayed through a staging Chatwoot. Simulated agents take labels from teacher or human labels with exact-prefix evidence, never from the model's own suggestions. Replay results are not production results and not evidence of model improvement.

Spec: [docs/architecture.md F3, F7](../../../docs/architecture.md). Task: E8.
