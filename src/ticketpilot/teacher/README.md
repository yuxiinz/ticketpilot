# `ticketpilot.teacher`

LLM labeling of public Twitter prefixes following the annotation guide, with prompt hashing and cost logging.

- This is the **only** code in `src/` that calls an external LLM API, and only on public data.
- Permitted pools: `train` (training data) and `simulation` (simulated-agent labels). `dev` only in validation mode, whose output goes to evaluation reports, never to training data. It refuses test-pool items and production data.
- Tests never make external calls.

Spec: [docs/data.md](../../../docs/data.md), `configs/teacher.yaml` in [docs/interfaces.md §2](../../../docs/interfaces.md). Tasks: B4, C2.
