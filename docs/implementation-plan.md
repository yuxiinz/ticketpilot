# Implementation plan (v3.3)

Each task fits one coding-agent session. Give the agent the task ID, this file, [AGENTS.md](../AGENTS.md) and the documents listed. Review the diff and run the tests before committing. Deliverables are defined by **scope**, not by results: a model that does not beat its baseline is a valid outcome, reported as a negative result.

Work the author does by hand (spike decisions, the A5 screenshot) is marked 👤. Since DOC2 there is no human annotation: dev and test carry reference labels from an LLM panel (data.md §3).

## Documentation maintenance

| ID | Task | Done when |
|---|---|---|
| DOC1 | Design v3.2: align evaluation, feedback targets, test access, inference bundles, webhook recovery and routing safety across the existing documents; documentation only | all six decisions have matching architecture, interface and implementation acceptance criteria; task dependencies and agent rules agree; Markdown links and whitespace checks pass; decisions recorded in roadmap |
| DOC2 | Design v3.3: replace human annotation with an independent two-LLM reference panel across all documents; documentation only | no task, spike or rule depends on human labels; panel rules (data.md §3), schemas (interfaces §2–3) and agent rules agree; decision recorded in roadmap |

DOC1 specifies future contracts; it does not complete their implementation tasks. When those contracts are implemented, write their tests first and add the pydantic models in the same change.

## Milestone A: Walking skeleton (phase 0, Oct 21–27)

👤 S2a can overlap A1–A5 after the lightweight B0 access guard is ready. B0 runs in phase 0; the Spark pipelines still wait for S2a.

| ID | Task | Read first | Done when |
|---|---|---|---|
| A0 | `git init`; update `.gitignore` (root PDFs, `spikes/**/logs/`); public GitHub repo | AGENTS.md | first commit pushed; no data, logs or secrets tracked |
| A1 | Tooling: `pyproject.toml` (Python 3.11), ruff, pytest, `Makefile` (`test`, `lint`, `up`, `setup-chatwoot`), GitHub Actions; packages in the planned layout with a README each (no placeholder services) | AGENTS.md, README | `make test` and CI pass |
| A2 | `contracts/systemone.py`; a redaction script that copies Spike 1 recordings into `tests/fixtures/chatwoot/` with tokens removed and SHA-256 pinned; contract tests | chatwoot-integration S1 | fixtures parse; no token strings in the repository (test); example responses validate |
| A3 | `text/`: normalization, masks, `raw_hash`, `conversation_key` (first three messages), `full_truncated` view | interfaces §1 | unit tests incl. masking collisions and the 20-message window |
| A4 | `serving/api.py`: bearer auth; label questions → keyword baseline over label **names** + decision score; unmapped-label path (returns 0, logged) tested with a fixture mapping; priority → heuristic rules; **any condition question → HTTP 422**; fail-safe (all labels 0 on internal error); `/healthz`, `/metrics` | architecture F1, F2 | tests: all keys answered; 401; 422 for conditions; 0 on internal error; unmapped label → 0 |
| A5 | `infra/`: Compose with Chatwoot `v4.19.0-ce` + `tp-api` + `tp-db`; `make setup-chatwoot` runs a Rails runner script that writes the four `InstallationConfig` keys, enables `captain_classifier`, creates the webhook with a secret, and creates test labels | chatwoot-integration Setup | a fresh `make up && make setup-chatwoot` shows suggestions from `tp-api` in the UI (screenshot in docs) |
| 👤 S2a | Model feasibility: `pools.yaml` v1 frozen; 150 reference-panel labels (two LLMs, not the teacher); about 2,000 teacher labels; `zero_shot`, `tfidf_lr` and `encoder_multilabel` compared; coarse learning curve | spikes S2a | `RESULTS.md` with intervals; R0–R4 decision recorded; `pools.yaml` v1 frozen |

## Milestone B: Data foundation and Spike S2b (phase 1)

B0 precedes S2a, B2/B3 and C1. B2 and B4 start after S2a, because they use the frozen `pools.yaml` and the S2a label set. B1 and B3 do not depend on S2a. B0 is pure Python and does not require the Spark pipelines.

| ID | Task | Done when |
|---|---|---|
| B0 | `eval/access.py` and contracts: build/freeze/audit/report access guard (data.md §5); dataset identity and protected partitions; sealed-index manifest/result contracts; append-only audit records and `--milestone` test-read ledger | tests deny frozen reads without a valid milestone, including alternate/raw routes; audit cannot open frozen files or export protected content; missing indexes fail closed; build cannot reopen a frozen identity; report entry is recorded before read and retained on failure |
| B1 | `etl/common.py`: Spark local session, manifest writer, leakage checker (thread ID + near-duplicate cluster), sealed fingerprint-index writer using B0 contracts | unit tests; checker fails on an injected leak; index provenance/checksums and candidate-only exclusion output validated |
| B2 | `etl/twitter.py`: CSV-safe parsing, thread reconstruction, masking, **pool assignment from `configs/pools.yaml`**, MinHash over customer turns | full-file run locally; pool counts and company counts in manifest; leakage check passes; the assignment reproduces S2a's (hash test vectors in CI, local check against the S2a sample) |
| B3 | `etl/bitext.py`: normalize, map categories, exact + leader near-duplicate clustering (no transitive merge), cluster-level stratified split, unseen intents; construct protected test partitions and seal exact/MinHash duplicate indexes through B0 (Bitext embedding index: C1) | manifest with counts per split and largest cluster size; leakage check passes; ordinary train/dev readers cannot open test partitions |
| B4 | Taxonomy, label mapping, annotation guide, teacher prompt and panel prompt as revised by S2a, versioned in `configs/` and `docs/`; `teacher/label.py` with cost logging (no external calls in tests), permitted pools and dev validation only; reference-labeling job (`configs/reference.yaml`): two independent members, per-label consensus with masked disagreements, assessed-label scope and provenance, test only in B0 build mode | teacher and panel run on 5 items end to end; disagreement yields unknown, not negative; teacher refuses test-pool items and dev items outside validation mode; the panel refuses the teacher's model, a shared provider, and test outside build mode (tests) |
| B5 | Spike S2b: panel agreement (inter-model κ, positive agreement, masked share), per-label teacher acceptance, test size | S2b results and decisions recorded; label set and `in_domain_companies` frozen |

## Milestone C: Labeled sets and training data (phase 1)

| ID | Task | Done when |
|---|---|---|
| C1 | Reference-label dev (about 300 items including S2a) and test through B0's build path; record agreed labels/scope and panel provenance; test size from agreed-positive prevalence, one prefix per thread and held-out-company share fixed before sampling; generate selected-prefix audit embeddings before freeze, and the Bitext test/unseen-test embedding index | datasets and protected indexes frozen with versions/hashes and fixed audit encoder/config; panel agreement and masked share reported; no test labels/text released to development |
| C2 | Teacher labeling run on the train pool (2,000–4,000 prefixes) for labels that passed S2b, after their acceptance is re-checked on the full dev set from C1; S2a's teacher labels are imported only if the prompt hash and guide version match | `labeled/twitter_teacher/v1` with manifest and cost; per-label acceptance on the full dev set recorded |
| C3 | `etl/m1_multilabel.py` and feature contracts: mapping/teacher targets with per-label masks, evidence and scope; audit candidate training data against dev and sealed test indexes through B0 | missing or unvalidated labels stay masked; partial all-zero rows are not out-of-scope negatives; mapping-consistency and injected-leak tests pass; no frozen-file access; revision fields reserved for E5 exports |

## Milestone D: Models and first milestone report (phase 1, target Nov 5)

| ID | Task | Done when |
|---|---|---|
| D1 | `eval/`: shared display policy, shown-precision, coverage (all / applicable), recall@3, zero-suggestion correctness, calibration, support, thread bootstrap, slices, fold-isolation helper and failure tests; JSON + Markdown report; reuse B0 guard | keyword dev report runs; candidate filtering, cutoff, top-3 and ties match redacted T15 fixtures; partial labels/undefined precision handled explicitly; report cannot bypass B0; outer-fold labels cannot affect fitted policy |
| D2 | `triage/train.py` families `keyword`, `tfidf_lr`, `zero_shot`; masked targets for trainable families; MLflow logging (config, data manifests, git SHA, hardware, time) | runs in MLflow with dev results; changing a masked target does not change fitted classifier; no dev labels fit base-model weights |
| D3 | `encoder_multilabel` on GPU (same script on NYU HPC / Colab), masked per-label loss, `full_truncated`, `name_only`. **Learning curve:** encoder and `tfidf_lr` on nested teacher subsets (sizes/seeds in `configs/m1_triage.yaml`, recipe fixed in advance), zero-shot/teacher references and full mix with Bitext as a separate point | changing masked targets leaves loss/gradients unchanged; dev results with intervals vs. D2; learning-curve plot; teacher-volume decision per data.md §4 |
| D4 | Nested dev cross-fitting of calibration and complete threshold/display policy (architecture §4); grouped outer folds, inner threshold search, separate all-dev release fit; Spike 3 | S3 and plots recorded; perturbing an outer fold's labels leaves its policy/predictions unchanged; candidate sets/top-3 match D1; insufficient support disables labels; release-fit results cannot enter gate metrics |
| D5 | Milestone report 1: the frozen test set read once for all families; README results table with intervals, cost and latency notes | ledger entry; README updated |

**If phase 1 runs late**, cut in this order:
1. Teacher volume (down to 2,000; the learning curve then ends at 2,000).
2. Dev size (down to 200; rarely needed, since panel labels are cheap).
3. Bitext near-duplicate refinements.

The panel's independence from the teacher, the reporting of panel agreement, and the test-set rule are not cut.

## Milestone E: Registry, feedback loop, serving (phase 2, November)

| ID | Task | Done when |
|---|---|---|
| 👤 S1b | Integration re-test T6b, T9–T15, T5b (after S2a); T15 runs before D1/D4 completion, remaining checks before E4 | `RESULTS.md` updated; redacted display-policy and raw-body fixtures available; decisions recorded |
| E1 | `registry/`: non-inferiority gate on fold-isolated dev decisions; complete inference-bundle contract, checksums, aliases, warm-up, atomic activation and rollback; request pinning and versioned cache | failing/undefined gate rejects; incompatible or failed load preserves active bundle; in-flight requests use one bundle; changed questions/bundle miss cache; rollback restores full outputs/config; all intended processes report active bundle |
| E2 | S4 serving envelope (3 cells, then the full grid); ONNX / INT8 / smaller encoder **only if** the target is missed | serving table; v1 `max_length` fixed |
| E3 | Durable prediction logging (local spool → Postgres) with backlog and drop counters | no lost rows in a DB-outage test; latency unchanged |
| E4 | Webhook intake/work contracts: raw-body HMAC, timestamp window, delivery de-duplication, meaningful filter; atomic event/work persistence; leased Postgres worker queue with bounded retries and requeue | redacted S1b fixture tests; failed commit gets no success ACK; duplicates create one work item; crash/lease expiry recovers; stale worker cannot complete; terminal failures retained |
| E5 | Path A: paginated S4 fetch, exact decision evidence, conversation revisions, reopen/late-event reconciliation, automation handling; feature export using C3 masks/provenance | recorded-event tests cover add/remove/re-add, duplicate status notifications, reopen and late events; uncertain prefixes excluded; final labels never backfill; current revisions export once; old manifests preserved |
| E6 | Path B: time-window links, optional hash check, expected shown set from shared display policy, ambiguity dropping, match metrics | ambiguous links dropped/countable; above-threshold labels outside top-3 are not marked shown; inferred attribution never creates targets |
| E7 | Replay evaluation, stratified by `label_source` and annotation scope | report alongside D1; full metrics require complete independent (reference or validated-teacher) labels; partial feedback reports observed-action agreement; trained-on source threads excluded across revisions/prefixes |
| E8 | Replay driver (`sim/`): simulation-pool threads into staging; suggestion triggering per S1b T11; teacher/reference labels with exact-prefix evidence carried through Path A | an hour of replay fills all tables; only simulation-pool threads replayed; source thread/prefix/evidence survives finalization; later labels cannot label earlier prefixes |
| 👤 S7 | Offline controlled company shift (after D5) | S7 results and decision recorded |
| E9 | Retraining cycle. **If S7 showed a measurable shift: controlled-shift demonstration.** Grocery-only champion as in S7; replay shifts to Amazon simulation threads with alert fixed in advance; export current eligible Path A revisions (`source = replay`) → C3 leakage audit/masked targets → train → gate → bundle activation; Amazon-slice dev before/after with paired intervals. **Otherwise: pipeline rehearsal** using the same guarded path | documented run with revision/audit/bundle provenance; report follows S7 claim rule or explicitly states rehearsal is not improvement evidence |
| E10 | Metrics/dashboard: stage latency, score distribution, zero-suggestion rate, unmapped labels, label mix, match rate; queue age/retries/failures, uncertain revisions and desired/active bundle IDs | screenshot in docs; injected worker/activation failures visible |
| E11 | `llm_reference` offline comparison (quality, latency, cost per request; its model is never a panel member); `latest_turn` view on dev; panel-labeled priority set (about 200 items) and heuristic evaluation | dev tables with intervals |
| E12 | Milestone report 2: the frozen test set read once for the phase-2 champion and the baselines, plus E9's before/after models on the Amazon slice if E9 ran the demonstration | ledger entry; README updated |

There is no milestone F, so that task IDs do not collide with the request flows F1–F7 in the architecture.

## Milestone G: M2 and M3 (phase 3)

| ID | Task | Done when |
|---|---|---|
| G1 | S6 simulator and configured routing consuming `M1Output`; default suggestion-only; verify existing Chatwoot atomic conditional assignment before enabling writes | simulation table; default makes no assignment writes; verified conditional path passes a concurrent-human-assignment test and ambiguous-write reconciliation; if capability absent, documented suggestion-only outcome completes task without a no-override claim for unconditional writes |
| G2 | Help Center ingestion and index; S5 case set | retrieval recall on the case set |
| G3 | `tp-gateway`: OpenAI-compatible endpoint (`developer` role), task detection, retrieval, pass-through, `draft_log` with conversation ID | Chatwoot "suggest reply" returns a grounded draft (manual E2E) |
| G4 | S5 blind review by the reference panel: base vs. base + retrieval | review table with inter-judge agreement; adopt or reject retrieval |

## Milestone H: Optional experiments (only after the above)

| ID | Experiment | Condition to start |
|---|---|---|
| H1 | Label generalization: cross-encoder over (text, label text) with label-text augmentation, or an intent-level head | phase 2 done; adopted only if it wins on dev |
| H2 | Isotonic calibration | dev has well over 200 positives per calibrated group |
| H3 | Segment-level scoring / MIL | S2b multi-request share ≥ 10% and a multi-instance training set exists |
| H4 | Contextual bandit router in the simulator | S6 shows a gap the mapping cannot close |
| H5 | SFT of the draft model; DPO / KTO | S5 shows style errors; reliable preference data exists |
| H6 | M4 proxy-risk experiment | time remains after G |
| H7 | Kafka replay stream for the Big Data course | the course project needs a streaming component |
| H8 | Real deployment | a real Chatwoot account with steady support traffic (for example ≥ 50 conversations per week) agrees to take part |
| H9 | Benchmark against Chatwoot's hosted classifier | access to the hosted service; only public data sent |
| H10 | Human audit of the reference panel: the author labels a random sample of about 100 dev items blind and reports panel–human agreement per label | time remains; never on test; the audit sample stays dev and never becomes training data |
