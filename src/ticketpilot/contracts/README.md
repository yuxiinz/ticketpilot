# `ticketpilot.contracts`

Pydantic models for every boundary: Chatwoot-facing payloads (S1 decision API, S3 webhooks, S4 responses) and internal schemas (text output, `M1Output`, inference-bundle manifest, access-guard and feedback records, dataset rows).

- **Source of truth:** [docs/interfaces.md](../../../docs/interfaces.md) and [docs/chatwoot-integration.md](../../../docs/chatwoot-integration.md). A schema change updates the document, the model and the contract tests in the same commit.
- **Chatwoot payloads** are tested against the redacted fixtures in `tests/fixtures/chatwoot/` (pinned by SHA-256). Do not invent payload shapes and never read `spikes/**/logs/` directly.

Tasks: A2 (`systemone.py`), A3 (`text.py`), A4 (`configs.py`), B0 (`access.py`), B1 (`datasets.py`), then C3, D1/D4, E1, E4/E5, G1 as their contracts are implemented.
