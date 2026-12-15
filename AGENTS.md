# Instructions for coding agents

## Evaluation isolation

- Dev makes every choice: family, hyperparameters, input view, calibration, operating point, teacher validation and the gate, using outer-fold predictions. Frozen test data is read only for milestone reports, through `AccessGuard.report`.
- Dev labels never become training data. The teacher labels only the train and simulation pools; reference labels come only from the reference-labeling job (`docs/data.md` §3); simulated agents use teacher or reference labels, never the model's own suggestions.
- Missing or inferred feedback is never a negative or ground truth: use `target_mask` and exact-prefix evidence.
- Never change the frozen fields of `configs/pools.yaml` v1. A failed leakage check fails the job.

## Claims

- Results come only from logged runs, each with its interval.
- Twitter quality metrics are agreement with the LLM reference panel; never call them human labels or ground truth.
- Replay and simulation are not production evidence. The only exception is the S7 claim rule.

## Chatwoot

- Pin `chatwoot/chatwoot:v4.19.0-ce` and configure it through `InstallationConfig` rows. Never modify Chatwoot's code.
- Verify webhook signatures on the raw body bytes. Routing stays suggestion-only until G1.
- Use only the redacted fixtures in `tests/fixtures/chatwoot/`; never invent payload shapes.

## Data

- The Twitter file has line breaks inside fields: parse it as CSV, never by lines.
