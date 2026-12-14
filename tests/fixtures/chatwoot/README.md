# Chatwoot fixtures (redacted)

Redacted copies of real Chatwoot v4.19.0 CE traffic, used by the contract tests. Do not edit these files by hand and do not invent payload shapes.

| File | Source | Content |
|---|---|---|
| `s1_requests.jsonl` | Spike 1 log, SHA-256 `d93cd2bf…2c15` (frozen in `spikes/s1-integration/RESULTS.md`) | the 20 `POST /v1/systemone` requests: 1 label suggestion, 1 priority suggestion, 18 automation conditions |
| `MANIFEST` | generated | SHA-256 of every fixture file (`shasum -a 256 -c MANIFEST`) |

Each record keeps `source_line` (line in the raw log), `recorded_at`, `method`, `path`, an allowlist of headers with the bearer token replaced by `Bearer <redacted>`, and the request body unchanged. The message texts are synthetic test inputs typed during the spike.

Regenerate with `uv run python -m scripts.redact_spike1_fixtures` (needs the local raw log, which is never committed); `--check` reports drift. Webhook and raw-body fixtures arrive with Spike S1b.
