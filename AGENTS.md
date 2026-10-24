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

- **Dev makes every choice.** Model family, hyperparameters, input view, calibration, operating point, teacher validation and the promotion gate use the dev set (out-of-fold scores), never the test set.
- **The frozen test set** (`data/labeled/twitter_test/`, Bitext `test` / `unseen_test`) is read only through the D1 test-set guard with `--milestone`, which appends to the ledger in `docs/roadmap.md`. No other code path may open it.
- **Dev labels are never training data.** Teacher predictions on dev are used only to validate the teacher.
- **Teacher labeling runs on the train pool only.** Never on dev or test text for training, never on production data.
- **Simulated agents take labels from teacher or human labels,** never from the model's own suggestions. Never replay test-pool threads through Chatwoot.
- **Pools come from `configs/pools.yaml`.** Splits are checked by thread ID and near-duplicate cluster. A failed leakage check fails the job; do not bypass it.
- **Inferred data stays inferred.** Label inferred data as inferred. Never treat `suggestion_outcome` rows as ground truth.

## Chatwoot specifics

- Target `chatwoot/chatwoot:v4.19.0-ce`. Configure it through `InstallationConfig` rows (see `docs/chatwoot-integration.md`), not environment variables.
- S1 condition questions (instructions with `description`) must return HTTP 422.
- Labels not in `configs/label_mapping.yaml` get 0 and are logged as unmapped.
- Verify webhook signatures on the raw body bytes, before parsing.
- Never modify Chatwoot's code.

## Never

- Commit anything under `data/`, `spikes/**/logs/`, model weights, `.env` files, tokens or keys.
- Call external LLM APIs from tests. The teacher job is the only code that calls one, and only on public data.
- Report a metric that was not logged, or a result without its interval.
- Describe replay or simulation results as production results or as evidence of model improvement.

## Environment

- Python 3.11, Java 17 (PySpark 3.5). Dependencies in `pyproject.toml`.
- `make test`, `make lint`, `make up`, `make setup-chatwoot`.
- The Twitter file is ~516 MB / 2.8M rows and contains line breaks inside fields: parse it as CSV, never by lines. Develop against `data/raw/twitter/sample.csv`.

## Style

Type hints everywhere; ruff clean; small functions named for what they do; Conventional Commits (`feat(serving): ...`).
