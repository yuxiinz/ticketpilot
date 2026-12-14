# Instructions for coding agents

TicketPilot serves ML triage to Chatwoot. `docs/` is the source of truth: if a task contradicts it, or two documents contradict each other, stop and say so instead of improvising.

## How to work

- One task ID from `docs/implementation-plan.md` at a time. Tests first; a task is done only when its "Done when" check passes.
- `make lint` and `make test` enforce the mechanical rules: nothing from `data/`, spike logs, weights or secrets in git; pydantic models only in `contracts/`; preprocessing only in `text/`; protected data only through `eval/access.py`; LLM SDKs only in `teacher/`; no network in tests. CI also checks Conventional Commits. When a check fails, fix the cause; never weaken, skip or route around it.
- A schema change updates `docs/interfaces.md` and its contract tests in the same change. Configurable choices go in `configs/*.yaml`.

## Evaluation isolation

- Dev makes every choice: family, hyperparameters, input view, calibration, operating point, teacher validation and the gate, using outer-fold predictions. Frozen test data is read only for milestone reports, through `AccessGuard.report`.
- Dev labels never become training data. The teacher labels only the train and simulation pools; reference labels come only from the reference-labeling job (`docs/data.md` §3); simulated agents use teacher or reference labels, never the model's own suggestions.
- Missing or inferred feedback is never a negative or ground truth: use `target_mask` and exact-prefix evidence.
- Never change the frozen fields of `configs/pools.yaml` v1. A failed leakage check fails the job.

## Claims

- Results come only from logged runs, each with its interval.
- Twitter quality metrics are agreement with the LLM reference panel; never call them human labels or ground truth.
- Replay and simulation are not production evidence. The only exception is the S7 claim rule (`docs/spikes.md`).

## Chatwoot

- Pin `chatwoot/chatwoot:v4.19.0-ce` and configure it through `InstallationConfig` rows. Never modify Chatwoot's code.
- Verify webhook signatures on the raw body bytes. Routing stays suggestion-only until G1.
- Use only the redacted fixtures in `tests/fixtures/chatwoot/`; never invent payload shapes.

## Data

- The Twitter file has line breaks inside fields: parse it as CSV, never by lines.
