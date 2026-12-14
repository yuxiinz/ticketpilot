# Instructions for coding agents

You are working on TicketPilot, an ML system that plugs into Chatwoot. Read `README.md` and the documents named in your task before writing code. The documents in `docs/` are the source of truth. If the task would contradict them, or two documents contradict each other, stop and say so instead of improvising.

## Working rules

- Work on **one task ID** from `docs/implementation-plan.md` at a time.
- Write or update tests first, then the code. A task is done only when its "Done when" check passes.
- Every boundary goes through a pydantic model in `src/ticketpilot/contracts/`. When a schema changes, update `docs/interfaces.md` and the contract tests in the same change.
- Chatwoot fixtures are the **redacted** copies in `tests/fixtures/chatwoot/` (made by the A2 script from Spike recordings, pinned by SHA-256). Do not invent payload shapes, and never copy from `spikes/**/logs/` directly.
- Text preprocessing lives only in `src/ticketpilot/text/` and is imported by both training and serving.
- Every configurable choice goes in `configs/*.yaml`.
- Training and evaluation runs log to MLflow. README results come only from logged runs, with confidence intervals.

## Evaluation isolation (hard rules)

- **Dev makes every choice.** Model family, hyperparameters, input view, calibration, operating point, teacher validation and the promotion gate use the dev set, never the test set. Dev decision metrics use outer-fold predictions whose calibration and thresholds were selected without that fold's labels; base models still train only on train data.
- **The frozen test set** (`data/labeled/twitter_test/`, Bitext `test` / `unseen_test`) is read only through the B0 test-set guard with `--milestone`, which appends to the ledger in `docs/roadmap.md`. D1 reuses this guard. No other code path may open it. Pre-freeze construction/reference labeling is restricted; later leakage audits use sealed label-free indexes and cannot reopen frozen files or raw copies (docs/data.md §5).
- **Dev labels are never training data.** Teacher predictions on dev are used only to validate the teacher.
- **Teacher labeling runs on the train pool (training data) and the simulation pool (simulated-agent labels) only.** On dev only to validate the teacher, never for training; never on test text or production data.
- **Reference labels come only from the reference-labeling job** (`configs/reference.yaml`, docs/data.md §3): two LLMs from different providers, neither the teacher's model, labeling independently. It is the only code allowed to call an LLM on dev or test text, and on test only in B0 build mode before freeze. Disagreements are masked, never resolved by the teacher or a model under evaluation. There is no human annotation; never call reference labels "human" or "ground truth".
- **Simulated agents take labels from teacher or reference labels,** never from the model's own suggestions. Replay only simulation-pool threads through Chatwoot. Simulation-pool text enters training only through the feedback loop (Path A, `source = replay`), and never enters dev or test.
- **Pools come from `configs/pools.yaml`.** Splits are checked by thread ID and near-duplicate cluster. A failed leakage check fails the job; do not bypass it. `pools.yaml` v1 is frozen: never change `hash_salt`, `test_only_companies`, `later_period_start` or `fractions` (`docs/data.md` §5).
- **Inferred data stays inferred.** Label inferred data as inferred. Never treat `suggestion_outcome` rows as ground truth.
- **Missing feedback is unknown.** Use per-label `target_mask` and exact-prefix evidence; absent/removed labels are not automatic negatives, and final labels never backfill earlier prefixes.

## Chatwoot specifics

- Target `chatwoot/chatwoot:v4.19.0-ce`. Configure it through `InstallationConfig` rows (see `docs/chatwoot-integration.md`), not environment variables.
- S1 condition questions (instructions with `description`) must return HTTP 422.
- Labels not in `configs/label_mapping.yaml` get 0 and are logged as unmapped.
- Verify webhook signatures on the raw body bytes, before parsing.
- Never modify Chatwoot's code.
- Routing defaults to suggestion-only. Automatic assignment requires G1 evidence of an atomic conditional write; read-then-write is not a no-override guarantee.

## Release and recovery

- Promote and roll back a complete immutable inference bundle, including preprocessing, mapping, calibration and thresholds. Pin one bundle per request; cache identity includes the bundle and ordered questions.
- Acknowledge webhooks only after events and required work commit. Workers use expiring leases, idempotent writes and revision-aware finalization; reopen and late events cannot silently duplicate training samples.

## Never

- Commit anything under `data/`, `spikes/**/logs/`, model weights, `.env` files, tokens or keys.
- Call external LLM APIs from tests. The teacher job and the reference-labeling job are the only code in `src/` that calls one, and only on public data.
- Report a metric that was not logged, or a result without its interval. Quality metrics on Twitter dev/test are agreement with the reference panel; report panel agreement and masked share with them.
- Describe replay or simulation results as production results or as evidence of model improvement. The only exception is a controlled-shift result reported under the S7 claim rule (`docs/spikes.md`).

## Environment

- Python 3.11, Java 17 (PySpark 3.5). Dependencies in `pyproject.toml`.
- `make test`, `make lint`, `make up`, `make setup-chatwoot`.
- The Twitter file is ~516 MB / 2.8M rows and contains line breaks inside fields: parse it as CSV, never by lines. Develop against `data/raw/twitter/sample.csv`.

## Style

Type hints everywhere; ruff clean; small functions named for what they do; Conventional Commits (`feat(serving): ...`).
