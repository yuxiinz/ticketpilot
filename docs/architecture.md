# System architecture (v3.3)

Reference design for implementation. Product reasoning: [design.md](design.md). External contracts, verified on Chatwoot v4.19.0: [chatwoot-integration.md](chatwoot-integration.md). Schemas: [interfaces.md](interfaces.md). Open questions decided by experiment: [spikes.md](spikes.md).

v3 incorporates two external design reviews (review 1: items #1–#20; review 2: items B1, H1–H6, M1–M12, L1–L10) and the results of [Spike 1](../spikes/s1-integration/RESULTS.md). v3.1 (2026-10-23) adds the S2a model-feasibility spike, exact and frozen pool rules, the teacher and simulation-pool rules, a learning curve for teacher volume, and the controlled-shift experiment (S7). Every change is traced in [roadmap.md](roadmap.md#decisions-log).

v3.2 (2026-10-30, DOC1) specifies fold-isolated decision policies, partial feedback targets, pre-freeze leakage indexes, complete inference bundles, recoverable webhook processing and conditional routing. These are implementation requirements, not completed capabilities.

v3.3 (2026-12-14, DOC2) removes human annotation. Dev, frozen test and the priority set are labeled by an independent reference panel of two LLMs ([data.md](data.md) §3), separate from the teacher. Their consensus labels are a reference, not ground truth, so every quality metric is reported as agreement with the panel.

## 0. Principles

1. **Walking skeleton first.** Build the whole path end to end with the simplest model, then improve models inside a working loop. (*Rules of ML*, rule 4.)
2. **Contracts before code**, copied from Chatwoot's source and from redacted recordings of real traffic (Spike 1 fixtures).
3. **One preprocessing path** shared by training and serving (`src/ticketpilot/text/`), to prevent training–serving skew.
4. **Three evaluation layers, strictly separated.** Dev and test carry reference labels from the LLM panel (no human annotation since DOC2). The **dev** set makes every choice (model, hyperparameters, calibration, operating point, teacher validation, promotion gate). The **frozen test** set is read only for milestone reports, and every read is logged. **Replay** results are supplementary. Test data never reaches training, calibration, selection, teacher prompts, retrieval indexes or simulation.
5. **Observed vs. inferred.** Logs and datasets mark what was observed and what was inferred (with a confidence). Nothing inferred is treated as ground truth.
6. **Every model has baselines, including one that needs no training.** A trained model must beat the zero-shot baseline to justify the training pipeline. Results that do not beat a baseline are reported as negative results, and the baseline ships.
7. **Optimizing and operational metrics are always reported together.**
8. **Pipelines, not models, are the deliverable.** (Fund, *Deploying ML systems*.)
9. **Fail safe per surface.** Labels: on internal error, return 0 for every label (no suggestions) and log the error. Conditions: return HTTP 422. Priority cannot be withheld in the UI, so the heuristic always answers.
10. **Build only what the current phase needs.** Later components have a reserved name and package, but no stub services or placeholder containers.
11. **Claims match evidence.** Replay through Chatwoot is not production traffic. A retraining cycle driven by simulated feedback rehearses the pipeline; it is not evidence that a model improved. The one exception is the controlled-shift experiment (S7, E9): its effect is measured on reference-labeled data with paired intervals, and the report states that the shift was constructed and that simulated-agent labels came from validated teacher labels. Even then it is not evidence that real agent feedback improves models.

## 1. Context and scope

```
                     ┌──────────── Chatwoot v4.19.0 CE (unchanged) ────────────┐
  customers ────────►│ inbox · suggest buttons · Copilot · webhooks · REST API  │
                     └──────┬───────────────────┬─────────────────┬──────▲─────┘
                 S1 /v1/systemone     S2 /v1/chat/completions   S3 events │ S4 REST
                            ▼                   ▼  (phase 3)      ▼       │
                     ┌──────────────────── TicketPilot ────────────────────┴─────┐
                     │ tp-api: S1 + webhook intake        tp-gateway (phase 3)   │
                     │ tp-worker: finalize, infer, route  tp-llm (phase 3)       │
                     │ Postgres (operational) · local Parquet zones · MLflow      │
                     └────────────────────────────────────────────────────────────┘
          offline:  Spark ETL · teacher labeling (public data only) · training · evaluation
```

**v1 scope envelope.**
- One deployment, one account, English.
- A declared label set of about 5–10 business labels. The account is modeled as a **retail / e-commerce support team**; the evaluation domain is the matching subset of Twitter companies (company lists in `configs/pools.yaml`, frozen after S2b).
- Transcripts truncated by a fixed policy.
- Latency target: label suggestions p95 ≤ 2 s on 4 vCPU with up to 5 concurrent requests. Spike 4 checks this target.
- Multi-account use needs a verified way to pass tenant identity through S1, which does not exist today.

## 2. Components

| Component | Phase | Responsibility |
|---|---|---|
| Chatwoot web, worker, Postgres, Redis | 0 | host system, official image pinned to `v4.19.0-ce` |
| `tp-api` | 0 | FastAPI: `POST /v1/systemone` (S1), `POST /webhooks/chatwoot` (S3), `/healthz`, `/metrics`; loads the current M1 model |
| `tp-db` | 0 | Postgres: prediction log, webhook events, observed labels, inferred outcomes |
| Spark ETL jobs | 1 | Twitter curation, near-duplicate detection, pool assignment, leakage checks; Bitext curation (B3) is plain Python, because the guard reads and writes bytes and the source is small |
| Teacher labeling job | 1 | labels Twitter **train-pool** prefixes (training data) and **simulation-pool** prefixes (labels for simulated agents) with a hosted LLM, following the annotation guide; dev only for validation; public data only, never test or production data |
| Reference-labeling job | 1 | two hosted LLMs from different providers, neither the teacher's model, label dev, test and the priority set independently; consensus per label, disagreements masked; the only LLM calls allowed on dev/test text (test only in B0 build mode, before freeze) |
| MLflow | 1 (tracking), 2 (registry) | experiment tracking; model registry with aliases `@champion`, `@challenger` |
| Local data zones | 1 | versioned Parquet under `data/` with manifests; MinIO only when multiple hosts need shared storage |
| `tp-worker` | 2 | finalization (Path A), inference of suggestion outcomes (Path B), replay evaluation; later M2 actions |
| `tp-gateway`, `tp-llm` | 3 | M3: OpenAI-compatible endpoint with retrieval; local LLM server |
| Vector index | 3 | M3 retrieval over Help Center articles |
| Kafka | optional | only as a bounded Big Data course experiment (replay stream), not a v1 dependency |

**Reserved names.** `routing/`, `drafting/`, `sim/` exist as packages; their responsibility is stated in the repository layout of `README.md`. No placeholder services are declared in Compose until their phase starts.

## 3. Request flows

### F1. Label and priority suggestions (S1, M1), synchronous

1. The agent clicks suggest. Chatwoot posts the transcript (≤ 20 latest public customer/agent messages) and the questions. For condition requests the transcript is read when the job runs (verified). Spike S1b checks whether the same holds for label suggestions.
2. `tp-api` authenticates, validates against the contract, normalizes the text with the shared code, and computes `raw_hash` (hash of the **unmasked** transcript) and `conversation_key` (hash of the first three messages in the window).
3. Label questions:
   - Every label that appears in `configs/label_mapping.yaml` is scored by M1 in **one forward pass**, then turned into a calibrated probability and a returned score (operating point mapped to 0.5).
   - A label that is **not in the mapping** (for example, one an admin added later) gets 0. It is logged with `label_mapped = false`, and the next config sync raises an alert.
4. The priority question is answered by the heuristic rules.
5. One `prediction_log` row per question is written through a durable local spool, so a database outage cannot fail the response. Spool backlog and dropped-row counters are monitored.
6. Respond. On internal error: every label question gets 0, and the error is logged; priority gets the heuristic default.

Each request pins one immutable inference bundle for its entire lifetime (§8). The cache key includes the configured account, `raw_hash`, the bundle ID and a hash of the complete ordered question payload (keys, kinds, instructions and criteria). Only identical keys within the configured TTL are repeats; each request still gets its own prediction log. Authentication, contract validation and condition rejection run before cache lookup. A changed label set or bundle cannot reuse an old response.

### F2. Automation conditions (S1)

Not supported in v1. Any question whose instructions contain `description` makes the whole request return **HTTP 422**. Verified in Spike 1: Chatwoot then treats the condition as unmet for both operators. If conditions are supported later, they must judge `latest_message` (the transcript may already contain later messages) and are limited to explicitly scoped semantics.

### F3. Feedback

| Path | Question it answers | Status of its output |
|---|---|---|
| **A. Observed labels** | what labels, priority and team did the conversation end with? | **observed** |
| **B. Suggestion outcomes** | did a final label come from a shown suggestion? | **inferred**, with confidence |
| **Replay evaluation** | how does a model score on real conversations handled in Chatwoot? | supplementary offline evaluation |

**Path A.**
1. `conversation_updated` / `conversation_status_changed` webhooks are verified (HMAC over the raw body), de-duplicated on `X-Chatwoot-Delivery`, and filtered to meaningful diffs (`label_list`, `priority`, `team_id`, `status`). In one Postgres transaction, store the raw event and create any required work item. Return success only after commit; a verified duplicate of a committed delivery can return success. Failed persistence returns a retryable error. Upstream retry guarantees are not assumed.
2. The worker claims work with an expiring lease, bounded retries with backoff, and a terminal failed state with explicit requeue. Processing is at least once; derived writes and marking work complete share a transaction and an idempotency key. S4 reads happen outside that transaction; before committing, verify the lease and the conversation revision. An expired worker cannot overwrite a newer result. Postgres holds the work queue; no additional broker is required.
3. On resolve, or after an inactivity timeout, fetch messages through paginated S4 and append a `labeled_conversation` revision with the observed final state and decision records. Each record contains the label action, event time, message cutoff, prefix and reconstruction status. Arrival time is not decision time. Missing or conflicting ordering evidence produces an uncertain record, excluded from training until resolved.
4. Reopen invalidates the current training eligibility; a later resolve creates a new revision. Late meaningful events trigger reconciliation and may supersede an earlier revision. A conversation-scoped state row serializes revision changes. Training exports use one eligible current revision per conversation and retain the revision IDs in their manifests; old dataset versions remain immutable. Repeated events and dual status/update notifications must not create duplicate samples.
5. These rows are training **candidates**, never dev or frozen-test data. A label missing from the final state is unknown, not a negative. A final label is not copied to earlier prefixes: targets require evidence at that exact decision prefix. `targets`, `target_mask` and per-label evidence express positive, negative and unknown supervision (data.md §6). Path B can affect eligibility or weight but cannot create target values. In replay, only simulation-pool threads and their independent teacher/reference evidence enter this path (§6).
6. **Automation rules.** A label added by an automation rule produces the same webhook as a label added by hand (Spike 1: identical payloads). The v1 deployment convention is: **no automation rules that add labels**. If Spike S1b shows that activity messages identify who changed a label, Path A uses them to set `label_source = automation`.

**Path B.**
1. **Primary match: time window.** A label change on conversation C at time t is linked to the label-suggestion requests logged in [t − W, t] (W in config, for example 120 s). In a single account with a few agents, this window usually holds one request.
2. **Check by hash.** If Spike S1b (T9) shows that the S1 transcript can be rebuilt exactly from S4 messages, the rebuilt transcript of C at the request time must match the logged `raw_hash`. If not, links are time-only and get a lower confidence.
3. A link is **dropped and counted** when the window holds more than one candidate request, or when the changed label was not among the request's questions.
4. Outcomes: `accepted_inferred` (a shown suggestion was applied), `added_independently` (a label was applied that was not shown), `automation` (when identifiable), `unknown` (shown, not applied). **No outcome is called "rejected"**, because Chatwoot does not report dismissals to the server.
5. The **match rate** is a monitored metric. A drop means the matching has broken silently.

**Replay evaluation.** A candidate model re-predicts finalized conversations at their decision-time prefixes and is compared with observed labels.
- The primary replay metric uses only labels with `label_source = added_independently`, plus conversations where nobody requested suggestions.
- Labels with `accepted_inferred` are reported as a separate stratum, because the champion's suggestions induced them and they favor challengers that agree with the champion.
- Replay complements the reference-labeled sets; it does not replace them. Partial ordinary feedback supports agreement on observed actions, not full precision/recall or zero-suggestion correctness. Those metrics require complete independent reference/validated-teacher labels for the exact prefix; report annotation coverage and omitted items. Inferred source strata never become ground truth.

### F4. Routing (S3 → M2 → S4), phase 3

1. On a new conversation, after the first customer message, the worker computes M1 output (`M1Output`, see [interfaces.md](interfaces.md) §1).
2. A **configured mapping** (label → team) proposes a team. If confidence is low or no mapping applies: no action.
3. Default to `suggest_only`: log the proposal without writing an assignment. Enable `conditional_assign` only after G1 verifies an existing Chatwoot API operation that atomically checks the expected assignment state/version and writes the team. A preceding GET and a TicketPilot-local lock do not prevent a human assignment between read and write. If this capability is absent, remain in `suggest_only`; do not modify Chatwoot or fall back to an unconditional POST.
4. With verified conditional writes, re-read before acting, preserve any existing team or human assignee, and treat a failed precondition as a skipped conflict. Record an action key and reconcile an ambiguous write outcome before retrying; retries must still carry the precondition.
5. Outcomes (later reassignment, time to first response) are logged for executed actions. Suggestion-only logs cannot establish routing effects.

### F5. Grounded reply drafts (S2, M3), phase 3

1. Copilot "suggest reply" posts a chat-completions request: `developer` + `user` messages, `stream: false`, model name from Chatwoot's router. The user message contains `Conversation ID: #N`.
2. The gateway identifies the reply-suggestion task and retrieves passages from the account's **reviewed Help Center articles**, with source, update time and validity.
   - Retrieved passages are ranked with M1 labels as a soft signal, always with an unfiltered fallback.
   - The gateway then calls the local LLM.
3. If retrieval finds nothing relevant, the draft asks a clarifying question or says it lacks information instead of inventing policy.
4. The draft is logged with the conversation ID. Follow-up refinements are logged as additional turns. The next agent message (`message_created`) is compared with the draft to infer sent-as-is / edited / replaced.

### F6. Escalation risk, optional

Offline experiment only, on a proxy target named for what it is ("negative customer follow-up within T hours"), with features computed strictly before the prediction time and censored observations handled. It is not a product feature.

### F7. Retraining

Manual in v1:
1. New data version → train.
2. Evaluate with fold-isolated calibration **and threshold selection** on dev (§4).
3. Run the gate against `@champion` (§7) and register `@challenger`.
4. Fit release calibration and thresholds on all dev, package the complete immutable inference bundle, then run staging checks (load, contract, integrity and compatibility tests) → promote alias `@champion` to that bundle.

Rollback moves the alias back to the previous complete bundle and uses the same atomic activation procedure (§8). Record both desired and active bundle IDs; alias movement alone is not successful activation. **The frozen test set is not read in this flow.** Drift- and performance-triggered retraining comes later, once the signals are trusted.

## 4. Label space and M1

### Two layers of labels

| Layer | What it is | Role |
|---|---|---|
| **Internal intents** | a fixed taxonomy (the 27 Bitext intents plus additions found during annotation) | defines what each business label means (annotation guide); converts Bitext rows into label targets |
| **Business labels** | the labels the account defines, usually **name only** in v1 deployments (Spike 1 recorded no descriptions) | model outputs |
| **Mapping** | versioned many-to-many config: business label ↔ intents, plus an optional description | deployment config |

The mapping also prevents a bug in naive negative sampling: if two intents map to the same business label, an example of one is **not** a negative for that label.

### Evaluation domain and label set

- **The domain.** The v1 account is modeled as a retail / e-commerce support team. Twitter has 108 companies, most of them airlines, telecoms, apps and games, and a rough keyword count matched only about a quarter of first tweets to the example labels.
- **In-domain and out-of-domain companies.** Evaluation therefore uses the retail / e-commerce companies whose requests match the label set ([data.md](data.md) §1 lists the candidates). The other companies form an **out-of-domain slice** that only measures false positives.
- **When the list and labels are fixed.** S2a revises and S2b freezes both the company list and the label set, from measured coverage and per-label prevalence.

### Input

- **v1 view.** v1 uses one input view, `full_truncated`: customer and agent turns of the decision-time prefix, keeping the most recent turns that fit `max_length`. This matches the "ever raised" semantics below.
- **Later views.** `latest_turn` is compared on dev in phase 2. Segment-level scoring (`segment_max`) and multiple-instance learning are optional experiments, because there is no multi-instance training set.

### Label semantics

A business label applies if the customer **raised that request anywhere in the transcript window** ("ever raised"), not only "still open". This matches how agents tag conversations, and is written into the annotation guide.

### Training data

| Source | What it contributes |
|---|---|
| Bitext train split | intents converted to label targets through the mapping; intents that map to no label become all-negative rows |
| **Teacher-labeled Twitter train pool** (default path) | in-domain, real-language targets for every label that passed teacher validation in S2b (re-checked on the full dev set) |
| Out-of-scope negatives | Twitter train-pool prefixes the teacher marked "none applies" (from in-domain and out-of-domain companies); optionally a public out-of-scope set such as CLINC150 (license checked first) |

**Teacher labeling**
- **What it is.** A strong hosted LLM labels Twitter train-pool prefixes, prompted with the annotation guide. It also labels simulation-pool prefixes, which simulated agents use as their labels (§6). Only public data is sent. Production conversations never go to an external service.
- **Validation.** S2a checks the teacher as a whole before any data engineering. S2b and the full dev set validate each label against the reference panel's agreed labels (precision, recall, intervals). Labels that fail are trained from Bitext only; dev labels are never training data.
- **Provenance.** The teacher model, prompt hash, guide version and cost go into the dataset manifest.
- **What this makes the project.** The trained model is a **distilled student**. The claim to test is that it keeps most of the teacher's quality on CPU inside the deployment, at a fraction of the cost and latency.

### Model families

| Family | Description | Role |
|---|---|---|
| `keyword` | label-name and mapped-intent keywords (phase 0: label names only) | non-ML baseline |
| `tfidf_lr` | TF-IDF + one-vs-rest logistic regression over business labels | simple ML baseline |
| `zero_shot` | off-the-shelf NLI model; hypothesis built from the label name; no training | training-free baseline; tests whether training is worth it |
| `encoder_multilabel` | small pretrained encoder fine-tuned with a sigmoid head over the declared business labels; one forward pass per request | **v1 main candidate** |
| `llm_reference` | local 7–8B instruct model answering the `noul` questions directly; offline only | reference point for quality vs. cost; also a teacher candidate |

**Why the head is over business labels, not intents.**
- Reference and teacher labels are at the business-label level: assessing 27+ intents per item would make the guide and prompts much longer and the labels noisier.
- The cost of this choice: a change to the account's label set requires retraining, which takes minutes. A declared label set makes that acceptable.
- Two optional experiments, adopted only if they win on dev: an intent-level head, and a cross-encoder over (text, label text) with label-text augmentation.

**Generalization** to unseen intents or renamed labels is measured (Bitext `unseen_test`, renamed-label tests) for `zero_shot` and for the optional experiments. It is not a v1 claim.

### Calibration and decision

- **Method.** Platt scaling per label (shared slope, optional per-label intercept), fitted on the **reference-labeled Twitter dev set only**; Bitext score distributions differ too much. Temperature scaling alone cannot move which scores cross 0.5, so it is not used. Isotonic regression is an option only once dev has well over 200 positives.
- **Cross-fitting.** 5 outer folds over dev threads, with near-duplicate groups kept together. For each outer fold, use only the remaining dev folds to fit calibration and choose thresholds/disabled labels. Use inner cross-fitting within that remainder to obtain calibration scores for threshold search; then refit the calibrator on the remainder, freeze the policy and apply it to the untouched outer fold. Base models train only on train-pool data; dev labels never fit their weights. The held-out fold cannot set support eligibility, calibration, thresholds or disabled labels for its own predictions.
- **Operating point.** Select per-label thresholds using a deterministic search configured before evaluation, maximizing coverage subject to each enabled label's **lower 95% bound** of shown precision being ≥ 0.8. Apply the complete display policy (§7) when checking a candidate threshold vector: top-3 competition couples labels. A threshold maps to 0.5 in the returned score. A label with insufficient fitting-fold support or no feasible threshold is disabled; zero shown suggestions have undefined precision and cannot satisfy the bound. Freeze the score transform, search grid/order, support rule and interval method in config. This selection bound is not an independent performance guarantee.
- **Evaluation versus release.** Aggregate outer-fold predictions for dev decision metrics and the gate; log folds and policy hashes. Fit release parameters on all dev only after selection, using the same inner procedure. Keep release-fit scores separate from out-of-fold evaluation. Repeated family/recipe selection on dev can still overfit dev; log those choices and reserve milestone claims for frozen test.
- **Logging.** `raw_score`, `calibrated_prob`, `returned_score` per label question. There is no separate abstention flag. The **zero-suggestion rate** (requests with no label ≥ 0.5) is the monitored quantity.

### Priority (v1)

Rules over intents and urgency cues (outage words, payment failure, deadlines), with a written rubric. A small independently labeled priority set is built in phase 2. A learned priority model waits until independent labels exist, since training on rule-generated labels would only reproduce the rules.

## 5. M2, M3, M4 (later phases)

**M2 routing.**
- **v1 of M2.** The configured mapping (F4), consuming `M1Output`.
- **Comparison.** In simulation it is compared with round-robin and with an **upper bound that uses true labels**.
- **When a bandit is worth building.** Only if the simulation explicitly models what the mapping cannot capture: unknown team capability, changing load or capacity.
- **Shadow mode.** Shadow logs cannot support off-policy (IPS) evaluation, because no shadow action is ever executed.

**M3 drafts.**
- **Knowledge source.** The account's reviewed Help Center articles. Twitter threads are not verified resolutions, so they are not a knowledge source.
- **Evaluation.** Blind review by the reference panel on a fixed case set: base model vs. base + retrieval (LLM judgment, reported as such).
- **SFT and DPO/KTO.** SFT is considered only if retrieval is stable and SFT shows an independent gain. DPO/KTO wait for reliable, independently validated preference data.

**M4.** Optional proxy experiment (F6).

## 6. Data pools

Pools are assigned deterministically by `configs/pools.yaml` (thread-ID hash, in-domain and held-out company lists, a time cut) **before any sampling**, including the S2a sample. The rules are exact ([data.md](data.md) §5), so S2a (pandas) and B2 (Spark) produce the same assignment, and `pools.yaml` v1 is frozen when the first sample is drawn.

| Pool | Content | Used for | Never used for |
|---|---|---|---|
| **train** | Bitext train split; Twitter train-pool threads (teacher-labeled); later, finalized production conversations | fitting models | evaluation |
| **dev** | Bitext dev split; reference-labeled Twitter dev set, including the S2a sample | every choice: family, hyperparameters, calibration, operating point, teacher validation, promotion gate | milestone claims |
| **simulation** | Twitter threads reserved for replay through Chatwoot, with teacher labels for simulated agents | pipeline and load tests; replay evaluation (supplementary); the controlled-shift demonstration (E9); training data only after passing through the feedback loop (`source = replay`) | direct training; evaluation claims |
| **frozen test** | reference-labeled Twitter test set (one prefix per thread); Bitext test and unseen-intent splits | **milestone reports only**, each read logged in the [test-read ledger](roadmap.md#test-set-reads) | everything else |

**Assignment and leakage**
- Pools are assigned by thread or conversation, then **checked by near-duplicate cluster**. If any member of a cluster falls in the test pool, the whole cluster leaves the other pools. A failed check fails the job.
- Twitter test also holds out some in-domain companies entirely. Threads started after a time cut go only to dev or test. The data spans only a few weeks, so this is a "later period", not a long-term time split.
- **Access boundary.** B0 implements the guard before any test artifacts are built. Dataset construction and reference-panel labeling may process assigned test items in the restricted build path before freezing; they cannot expose them to model development. At freeze, seal label-free duplicate indexes and the dataset manifest. Later leakage audits use only those indexes and return candidate exclusions and counts, never test text, labels or vectors. Frozen test files remain accessible only through `--milestone` report mode, with a ledger entry; audit mode cannot open them or rebuild indexes from raw copies. Details: data.md §5.

**Restrictions on the teacher**
- The teacher labels train-pool text (training data) and simulation-pool text (labels for simulated agents) only.
- The teacher's predictions on dev are used only to validate it against reference labels. They never become training data.
- The teacher is never a member of the reference panel.
- The teacher never sees test text.

**Simulated and replayed feedback**
- Simulated agents take their labels from teacher or reference labels of simulation-pool threads, **never from the model's own suggestions** (that would be self-training).
- Only simulation-pool threads are replayed; dev and test threads never are.
- Finalized replay conversations may become training data (`source = replay`). This is the only way simulation-pool text enters training. A replay conversation used to train a model is excluded from that model's replay evaluation.

## 7. Evaluation and gate

**Metrics**
- Precision of shown suggestions; coverage, reported over all conversations **and** over conversations with ≥ 1 applicable label; recall@3; zero-suggestion correctness; calibration near the operating point; per-label support.
- Slices: in-domain vs. out-of-domain (false-positive rate). Priority accuracy against the panel's priority labels (phase 2).
- precision@3 is defined over **shown** suggestions only (denominator = number shown; conversations with zero shown are counted in coverage).
- **Display policy.** One shared policy takes the ordered candidate questions, returned scores and pinned Chatwoot contract: filter to requested labels, retain scores ≥ 0.5, rank by returned score, and keep at most 3. Already-applied labels are absent from the request. Offline sets without UI state explicitly use all declared labels and no prior assignments; replay uses recorded candidates. Tie behavior must be verified against the pinned client and captured in redacted fixtures before claiming display parity. A policy-computed shown set means expected display, not proof that the browser rendered it. Path B uses that set, not all scores above threshold.
- Uncertainty: bootstrap that **resamples threads**, not prefixes. 95% intervals in every results table.
- Reference coverage: every table reports the panel's agreement and the share of masked item–label pairs, because scoring only agreed labels favors easier items.
- Per-label metrics enter decisions only for labels with ≥ 30 positives in the set. Others are reported descriptively.
- For fold-specific threshold eligibility, apply the configured support rule only to fitting folds; report aggregate evaluation support separately. Undefined precision or insufficient gate evidence blocks promotion rather than being filled with 0 or 1. Paired comparisons use identical outer folds and candidate sets; their intervals describe fixed candidate recipes and do not erase adaptive dev reuse.

**Gate: non-inferiority, on dev.** δ is fixed before any data is seen. A challenger is promoted if all four conditions hold:
- **(a) Precision.** The 95% lower bound of the paired, thread-level bootstrap difference in shown-suggestion precision (challenger − champion), on out-of-fold dev scores, is above −δ, with δ = 0.05.
- **(b) Coverage.** The same test for coverage, with δ_c = 0.05.
- **(c) Failure tests.** The templated failure-mode tests pass.
- **(d) Latency.** Latency stays within the envelope.

**How to read the gate.** Passing means "no regression larger than 5 points was detected". It does not mean the challenger is better.
- Spike 3 estimates the interval width that dev supports. If the width exceeds δ, either dev grows or δ is relaxed and the README says so.
- Dev is reused across cycles. The number of gate evaluations on dev is logged, and each cycle adds a small batch of newly reference-labeled items.

**Milestone report.** The frozen test set is evaluated once per milestone, for the champion and all baselines, with an entry in the test-read ledger. It never changes a decision taken in that milestone.

## 8. Serving and operational metrics

**Inference bundle.** A content-addressed manifest binds weights (or baseline artifacts), tokenizer/vocabulary, preprocessing implementation version, ordered label mapping, calibration parameters, thresholds/disabled labels, score transform/display policy, input view/truncation, priority rules and response-affecting config. All files have checksums and a contract/runtime compatibility version. Register this complete bundle in MLflow; mutable external YAML must not silently change an active bundle. Operational settings such as queue leases can change independently when they do not change predictions.

**Activation.** Download/load into a separate candidate handle, validate checksums and compatibility, run warm-up and fixture checks, then atomically swap the active handle. In-flight requests retain their previous handle. Failure preserves the old bundle and emits an activation error; readiness fails if no valid bundle exists. Log the active `bundle_id` on every prediction and retain the prior bundle for rollback. Each API process exposes its active ID; activation is complete only when all intended processes acknowledge it. Mixed versions during rollout remain identifiable in logs. Cache entries are namespaced by bundle and ordered questions (F1).

- Inference modes: M1 online (an agent is waiting); M2 asynchronous; M3 online, non-streaming (Spike 1: `stream: false`); M4 offline.
- **Target:** label suggestions p95 ≤ 2 s on 4 vCPU with up to 5 concurrent requests (agents clicking at the same time). The hard limit is Chatwoot's 15 s client timeout. Condition bursts do not count, since conditions get 422.
- Spike 4 measures `max_length` {128, 256, 512} × concurrency {1, 5} and describes the envelope as a Pareto front. Phase 1 measures 2–3 cells; the full grid runs in phase 2.
- ONNX, quantization or a smaller encoder are introduced only if the base model misses the target.
- Latency is reported per stage: input preparation, inference, response.
- Training is reported with time to target metric, GPU-hours and peak memory; teacher labeling with tokens and cost.

## 9. Monitoring, drift and guardrails

| Shift | Example | Signal | Response |
|---|---|---|---|
| Covariate: P(X) changes | a new channel brings shorter, informal messages | input statistics, embedding distance (no labels needed) | slice metrics; add data; retrain |
| Label: P(y) changes | an outage spikes "order" conversations | predicted-label mix vs. recent baseline | expected bursts; if persistent, refit calibration and operating point |
| Concept: P(y\|X) changes | a policy change redefines a label | inferred acceptance, correction rate, replay accuracy | retrain on recent data; alert admin |
| Other pieces change | Chatwoot alters the request format; an admin adds a label | contract-validation error counter; unmapped-label counter; CI contract tests | fix adapter; update mapping; pin version |

Also monitored: latency per stage, error rate, spool backlog and dropped prediction rows, **Path B match rate** and ambiguous-match rate, **zero-suggestion rate**, webhook oldest-pending age/retries/terminal failures, uncertain or superseded feedback revisions, and desired/active bundle IDs with activation failures.

The controlled-shift demonstration (E9, if S7 shows a measurable drop) exercises the covariate-shift row end to end: drift alert, retraining, gate, promotion, and the effect on reference-labeled data.

## 10. Security and privacy

- S1/S2: bearer token. S3: HMAC-SHA256 over `"<timestamp>.<raw body>"`, verified on the raw bytes before parsing; stale timestamps rejected; de-duplication on delivery ID. S4: a dedicated user token with minimum role.
- PII masked before data enters curated zones. Raw transcripts in operational tables have a retention period.
- Production text never leaves the deployment. The teacher job runs only on the public Twitter dataset.
- Recorded fixtures are redacted (tokens, secrets) before they enter the repository.
- Single-account assumption is enforced: requests are rejected if the configured account does not match webhook payloads.

## 11. Open questions

1. Can the S1 transcript be rebuilt exactly from S4, do activity messages identify the actor of a label change, can suggestions be triggered programmatically? Spike S1b.
2. Whether a student trained on teacher labels beats `zero_shot`, overall teacher quality, coverage and prevalence: S2a. Agreement, per-label teacher quality, the frozen label set and company list: S2b.
3. Achievable precision/coverage operating point and dev interval width: Spike 3.
4. Serving envelope against the fixed target: Spike 4.
5. Whether the Copilot accept-button issue reproduces with realistic latency (upstream report or not).
6. Upstream: propose passing `conversation_id` (and account ID) in the S1 `state`. This would make Path B exact and enable multi-account use.
7. How many teacher labels are worth buying: the D3 learning curve.
8. Whether a constructed company shift degrades M1 measurably, and how many labels recovery needs: S7.
9. Exact top-3 tie behavior: S1b T15. Atomic conditional assignment support: G1; automatic routing stays disabled unless verified.
