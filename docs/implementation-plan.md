# Implementation plan (v3)

Each task fits one coding-agent session. Give the agent the task ID, this file, [AGENTS.md](../AGENTS.md) and the documents listed. Review the diff and run the tests before committing. Deliverables are defined by **scope**, not by results: a model that does not beat its baseline is a valid outcome, reported as a negative result.

Human-only work (spikes, annotation) is marked 👤.

## Milestone A: Walking skeleton (phase 0, Oct 21–24)

| ID | Task | Read first | Done when |
|---|---|---|---|
| A0 | `git init`; update `.gitignore` (root PDFs, `spikes/**/logs/`); private GitHub repo | AGENTS.md | first commit pushed; no data, logs or secrets tracked |
| A1 | Tooling: `pyproject.toml` (Python 3.11), ruff, pytest, `Makefile` (`test`, `lint`, `up`, `setup-chatwoot`), GitHub Actions; packages in the planned layout with a README each (no placeholder services) | AGENTS.md, README | `make test` and CI pass |
| A2 | `contracts/systemone.py`; a redaction script that copies Spike 1 recordings into `tests/fixtures/chatwoot/` with tokens removed and SHA-256 pinned; contract tests | chatwoot-integration S1 | fixtures parse; no token strings in the repository (test); example responses validate |
| A3 | `text/`: normalization, masks, `raw_hash`, `conversation_key` (first three messages), `full_truncated` view | interfaces §1 | unit tests incl. masking collisions and the 20-message window |
| A4 | `serving/api.py`: bearer auth; label questions → keyword baseline over label **names** + decision score; unmapped-label path (returns 0, logged) tested with a fixture mapping; priority → heuristic rules; **any condition question → HTTP 422**; fail-safe (all labels 0 on internal error); `/healthz`, `/metrics` | architecture F1, F2 | tests: all keys answered; 401; 422 for conditions; 0 on internal error; unmapped label → 0 |
| A5 | `infra/`: Compose with Chatwoot `v4.19.0-ce` + `tp-api` + `tp-db`; `make setup-chatwoot` runs a Rails runner script that writes the four `InstallationConfig` keys, enables `captain_classifier`, creates the webhook with a secret, and creates test labels | chatwoot-integration Setup | a fresh `make up && make setup-chatwoot` shows suggestions from `tp-api` in the UI (screenshot in docs) |
| 👤 S1b | Integration re-test T6b, T9–T14, T5b | spikes S1b | `RESULTS.md` updated; decisions recorded |

## Milestone B: Data foundation and Spike 2 (phase 1)

| ID | Task | Done when |
|---|---|---|
| B1 | `etl/common.py`: Spark local session, manifest writer, leakage checker (thread ID + near-duplicate cluster) | unit tests; checker fails on an injected leak |
| B2 | `etl/twitter.py`: CSV-safe parsing, thread reconstruction, masking, **pool assignment from `configs/pools.yaml`**, MinHash over customer turns | full-file run locally; pool counts and company counts in manifest; leakage check passes |
| B3 | `etl/bitext.py`: normalize, map categories, exact + leader near-duplicate clustering (no transitive merge), cluster-level stratified split, unseen intents | manifest with counts per split and largest cluster size; leakage check passes |
| B4 | Taxonomy, label mapping, annotation guide v0, teacher prompt v0; a small labeling tool (CLI or local page) that hides model output and writes `labeled/` with provenance; `teacher/label.py` with cost logging (no external calls in tests) | tool and teacher run on 5 items end to end |
| 👤 B5 | Spike 2: sample from the dev pool, human labels (two annotators), teacher labels, `tfidf_lr` (Bitext) and `zero_shot` AUPRC | S2 results and decisions recorded; `pools.yaml` company lists and label set frozen |

## Milestone C: Labeled sets and training data (phase 1)

| ID | Task | Done when |
|---|---|---|
| 👤 C1 | Annotate the dev set (about 200–300 items including S2) and the frozen test set (size from S2, one prefix per thread) | sets frozen with version and hash; κ / positive agreement reported |
| C2 | Teacher labeling run on the train pool (2,000–4,000 prefixes) for labels that passed S2 | `labeled/twitter_teacher/v1` with manifest and cost |
| C3 | `etl/m1_multilabel.py`: Bitext targets through the mapping, teacher targets, out-of-scope negatives; embedding near-duplicate check of dev/test against training data | negative-type counts; mapping-consistency test; leakage check passes |

## Milestone D: Models and first milestone report (phase 1, target Nov 5)

| ID | Task | Done when |
|---|---|---|
| D1 | `eval/`: shown-precision, coverage (all / applicable), recall@3, zero-suggestion correctness, calibration near the operating point, per-label support, thread-level bootstrap, in/out-of-domain slices, cross-fitting helper, templated failure tests; JSON + Markdown report. A **test-set guard**: reading a test set requires `--milestone <name>` and appends to the ledger | report runs on the keyword baseline using dev; guard test fails without the flag |
| D2 | `triage/train.py` families `keyword`, `tfidf_lr`, `zero_shot`; MLflow logging (config, data manifests, git SHA, hardware, time) | runs in MLflow with dev results |
| D3 | `encoder_multilabel` on GPU (same script on NYU HPC / Colab), `full_truncated`, `name_only` | dev results with intervals vs. D2 |
| D4 | Calibration: cross-fitted Platt; per-label operating point on the lower precision bound; returned decision score (Spike 3) | S3 recorded; calibration and precision–coverage plots |
| D5 | Milestone report 1: the frozen test set read once for all families; README results table with intervals, cost and latency notes | ledger entry; README updated |

**If phase 1 runs late**, cut in this order:
1. Teacher volume (down to 2,000).
2. Dev size (down to 200).
3. Bitext near-duplicate refinements.

Human-label rigor and the test-set rule are not cut.

## Milestone E: Registry, feedback loop, serving (phase 2, November)

| ID | Task | Done when |
|---|---|---|
| E1 | `registry/`: non-inferiority gate (paired thread bootstrap on out-of-fold dev), aliases, promote/rollback; `tp-api` loads `@champion` and reloads on demand | a worse model is not promoted; rollback test |
| E2 | S4 serving envelope (3 cells, then the full grid); ONNX / INT8 / smaller encoder **only if** the target is missed | serving table; v1 `max_length` fixed |
| E3 | Durable prediction logging (local spool → Postgres) with backlog and drop counters | no lost rows in a DB-outage test; latency unchanged |
| E4 | Webhook intake: HMAC on raw body, timestamp window, delivery de-duplication, meaningful-diff filter | tests with redacted S1b raw-body fixtures, replays and reordering |
| E5 | Path A: finalization, S4 transcript fetch (paginated), decision-time prefixes, `labeled_conversation`, automation handling per S1b | integration test on recorded events |
| E6 | Path B: time-window links, hash check if S1b T9 passed, ambiguity dropping, `match_stats`, match-rate metric | ambiguous links dropped and counted |
| E7 | Replay evaluation job, stratified by `label_source` | report alongside D1 |
| E8 | Replay driver (`sim/`): simulation-pool threads into a staging Chatwoot; suggestions triggered as S1b T11 allows; simulated agent labels from teacher/human labels | an hour of replay fills all tables; never touches test threads |
| E9 | One retraining cycle as a **pipeline rehearsal**: new data version → train → gate → promote or reject | documented run; the report states that the outcome is not evidence of improvement |
| E10 | Metrics and a dashboard: stage latency, score distribution, zero-suggestion rate, unmapped labels, label mix, match rate | screenshot in docs |
| E11 | `llm_reference` offline comparison (quality, latency, cost per request); `latest_turn` view on dev; independent priority set (about 100 items) and heuristic evaluation | dev tables with intervals |

There is no milestone F, so that task IDs do not collide with the request flows F1–F7 in the architecture.

## Milestone G: M2 and M3 (phase 3)

| ID | Task | Done when |
|---|---|---|
| G1 | S6 simulator; configured label → team routing with re-read, no-override and idempotency, consuming `M1Output` | simulation table: round-robin vs. mapping vs. upper bound |
| G2 | Help Center ingestion and index; S5 case set | retrieval recall on the case set |
| G3 | `tp-gateway`: OpenAI-compatible endpoint (`developer` role), task detection, retrieval, pass-through, `draft_log` with conversation ID | Chatwoot "suggest reply" returns a grounded draft (manual E2E) |
| G4 | S5 blind review: base vs. base + retrieval | review table; adopt or reject retrieval |

## Milestone H: Optional experiments (only after the above)

| ID | Experiment | Condition to start |
|---|---|---|
| H1 | Label generalization: cross-encoder over (text, label text) with label-text augmentation, or an intent-level head | phase 2 done; adopted only if it wins on dev |
| H2 | Isotonic calibration | dev has well over 200 positives per calibrated group |
| H3 | Segment-level scoring / MIL | S2 multi-request share ≥ 10% and a multi-instance training set exists |
| H4 | Contextual bandit router in the simulator | S6 shows a gap the mapping cannot close |
| H5 | SFT of the draft model; DPO / KTO | S5 shows style errors; reliable preference data exists |
| H6 | M4 proxy-risk experiment | time remains after G |
| H7 | Kafka replay stream for the Big Data course | the course project needs a streaming component |
| H8 | Real deployment | a real Chatwoot account with steady support traffic (for example ≥ 50 conversations per week) agrees to take part |
| H9 | Benchmark against Chatwoot's hosted classifier | access to the hosted service; only public data sent |
