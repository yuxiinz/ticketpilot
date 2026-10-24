# System architecture (v3)

Reference design for implementation. Product reasoning: [design.md](design.md). External contracts, verified on Chatwoot v4.19.0: [chatwoot-integration.md](chatwoot-integration.md). Schemas: [interfaces.md](interfaces.md). Open questions decided by experiment: [spikes.md](spikes.md).

v3 incorporates two external design reviews (review 1: items #1–#20; review 2: items B1, H1–H6, M1–M12, L1–L10) and the results of [Spike 1](../spikes/s1-integration/RESULTS.md). Every change is traced in [roadmap.md](roadmap.md#decisions-log).

## 0. Principles

1. **Walking skeleton first.** Build the whole path end to end with the simplest model, then improve models inside a working loop. (*Rules of ML*, rule 4.)
2. **Contracts before code**, copied from Chatwoot's source and from redacted recordings of real traffic (Spike 1 fixtures).
3. **One preprocessing path** shared by training and serving (`src/ticketpilot/text/`), to prevent training–serving skew.
4. **Three evaluation layers, strictly separated.** The **dev** set makes every choice (model, hyperparameters, calibration, operating point, teacher validation, promotion gate). The **frozen test** set is read only for milestone reports, and every read is logged. **Replay** results are supplementary. Test data never reaches training, calibration, selection, teacher prompts, retrieval indexes or simulation.
5. **Observed vs. inferred.** Logs and datasets mark what was observed and what was inferred (with a confidence). Nothing inferred is treated as ground truth.
6. **Every model has baselines, including one that needs no training.** A trained model must beat the zero-shot baseline to justify the training pipeline. Results that do not beat a baseline are reported as negative results, and the baseline ships.
7. **Optimizing and operational metrics are always reported together.**
8. **Pipelines, not models, are the deliverable.** (Fund, *Deploying ML systems*.)
9. **Fail safe per surface.** Labels: on internal error, return 0 for every label (no suggestions) and log the error. Conditions: return HTTP 422. Priority cannot be withheld in the UI, so the heuristic always answers.
10. **Build only what the current phase needs.** Later components have a reserved name and package, but no stub services or placeholder containers.
11. **Claims match evidence.** Replay through Chatwoot is not production traffic. A retraining cycle driven by simulated feedback rehearses the pipeline; it is not evidence that a model improved.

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
- A declared label set of about 5–10 business labels. The account is modeled as a **retail / e-commerce support team**; the evaluation domain is the matching subset of Twitter companies (fixed in `configs/pools.yaml` after Spike 2).
- Transcripts truncated by a fixed policy.
- Latency target: label suggestions p95 ≤ 2 s on 4 vCPU with up to 5 concurrent requests. Spike 4 checks this target.
- Multi-account use needs a verified way to pass tenant identity through S1, which does not exist today.

## 2. Components

| Component | Phase | Responsibility |
|---|---|---|
| Chatwoot web, worker, Postgres, Redis | 0 | host system, official image pinned to `v4.19.0-ce` |
| `tp-api` | 0 | FastAPI: `POST /v1/systemone` (S1), `POST /webhooks/chatwoot` (S3), `/healthz`, `/metrics`; loads the current M1 model |
| `tp-db` | 0 | Postgres: prediction log, webhook events, observed labels, inferred outcomes |
| Spark ETL jobs | 1 | Bitext and Twitter curation, near-duplicate detection, pool assignment, leakage checks |
| Teacher labeling job | 1 | labels Twitter **train-pool** prefixes with a hosted LLM, following the annotation guide; public data only, never production data |
| MLflow | 1 (tracking), 2 (registry) | experiment tracking; model registry with aliases `@champion`, `@challenger` |
| Local data zones | 1 | versioned Parquet under `data/` with manifests; MinIO only when multiple hosts need shared storage |
| `tp-worker` | 2 | finalization (Path A), inference of suggestion outcomes (Path B), replay evaluation; later M2 actions |
| `tp-gateway`, `tp-llm` | 3 | M3: OpenAI-compatible endpoint with retrieval; local LLM server |
| Vector index | 3 | M3 retrieval over Help Center articles |
| Kafka | optional | only as a bounded Big Data course experiment (replay stream), not a v1 dependency |

**Reserved names.** `routing/`, `drafting/`, `sim/` exist as packages with a README stating their responsibility. No placeholder services are declared in Compose until their phase starts.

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

Repeated clicks on the same transcript are served from a short cache and logged as repeats.

### F2. Automation conditions (S1)

Not supported in v1. Any question whose instructions contain `description` makes the whole request return **HTTP 422**. Verified in Spike 1: Chatwoot then treats the condition as unmet for both operators. If conditions are supported later, they must judge `latest_message` (the transcript may already contain later messages) and are limited to explicitly scoped semantics.

### F3. Feedback

| Path | Question it answers | Status of its output |
|---|---|---|
| **A. Observed labels** | what labels, priority and team did the conversation end with? | **observed** |
| **B. Suggestion outcomes** | did a final label come from a shown suggestion? | **inferred**, with confidence |
| **Replay evaluation** | how does a model score on real conversations handled in Chatwoot? | supplementary offline evaluation |

**Path A.**
1. `conversation_updated` / `conversation_status_changed` webhooks are verified (HMAC over the raw body), de-duplicated on `X-Chatwoot-Delivery`, stored raw, and filtered to meaningful diffs (`label_list`, `priority`, `team_id`, `status`).
2. On resolve, or after an inactivity timeout, the worker fetches messages through S4 and writes a `labeled_conversation` row with the observed final state, plus **decision-time prefixes**: the transcript as it was at each label decision, reconstructed from message timestamps.
3. These rows are training **candidates**. Their weight depends on `label_source` (from Path B), and they never enter the frozen test set.
4. **Automation rules.** A label added by an automation rule produces the same webhook as a label added by hand (Spike 1: identical payloads). The v1 deployment convention is: **no automation rules that add labels**. If Spike S1b shows that activity messages identify who changed a label, Path A uses them to set `label_source = automation`.

**Path B.**
1. **Primary match: time window.** A label change on conversation C at time t is linked to the label-suggestion requests logged in [t − W, t] (W in config, for example 120 s). In a single account with a few agents, this window usually holds one request.
2. **Check by hash.** If Spike S1b (T9) shows that the S1 transcript can be rebuilt exactly from S4 messages, the rebuilt transcript of C at the request time must match the logged `raw_hash`. If not, links are time-only and get a lower confidence.
3. A link is **dropped and counted** when the window holds more than one candidate request, or when the changed label was not among the request's questions.
4. Outcomes: `accepted_inferred` (a shown suggestion was applied), `added_independently` (a label was applied that was not shown), `automation` (when identifiable), `unknown` (shown, not applied). **No outcome is called "rejected"**, because Chatwoot does not report dismissals to the server.
5. The **match rate** is a monitored metric. A drop means the matching has broken silently.

**Replay evaluation.** A candidate model re-predicts finalized conversations at their decision-time prefixes and is compared with observed labels.
- The primary replay metric uses only labels with `label_source = added_independently`, plus conversations where nobody requested suggestions.
- Labels with `accepted_inferred` are reported as a separate stratum, because the champion's suggestions induced them and they favor challengers that agree with the champion.
- Replay complements the human-labeled sets; it does not replace them.

### F4. Routing (S3 → M2 → S4), phase 3

1. On a new conversation, after the first customer message, the worker computes M1 output (`M1Output`, see [interfaces.md](interfaces.md) §1).
2. A **configured mapping** (label → team) proposes a team. If confidence is low or no mapping applies: no action.
3. Before acting, the worker re-reads the conversation (S4) and assigns only if the team is still unset. It **never overrides a human assignment**. Actions are idempotent per conversation.
4. Outcomes (later reassignment, time to first response) are logged for evaluation.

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
2. Evaluate with out-of-fold calibrated scores on dev.
3. Run the gate against `@champion` (§7) and register `@challenger`.
4. Staging check (load test, contract tests) → promote alias `@champion`.

Rollback moves the alias back. **The frozen test set is not read in this flow.** Drift- and performance-triggered retraining comes later, once the signals are trusted.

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
- **When the list and labels are fixed.** Spike 2 fixes both the company list and the label set, from measured coverage and per-label prevalence.

### Input

- **v1 view.** v1 uses one input view, `full_truncated`: customer and agent turns of the decision-time prefix, keeping the most recent turns that fit `max_length`. This matches the "ever raised" semantics below.
- **Later views.** `latest_turn` is compared on dev in phase 2. Segment-level scoring (`segment_max`) and multiple-instance learning are optional experiments, because there is no multi-instance training set.

### Label semantics

A business label applies if the customer **raised that request anywhere in the transcript window** ("ever raised"), not only "still open". This matches how agents tag conversations, and is written into the annotation guide.

### Training data

| Source | What it contributes |
|---|---|
| Bitext train split | intents converted to label targets through the mapping; intents that map to no label become all-negative rows |
| **Teacher-labeled Twitter train pool** (default path) | in-domain, real-language targets for every label that passed teacher validation in Spike 2 |
| Out-of-scope negatives | Twitter train-pool prefixes the teacher marked "none applies" (from in-domain and out-of-domain companies); optionally a public out-of-scope set such as CLINC150 (license checked first) |

**Teacher labeling**
- **What it is.** A strong hosted LLM labels Twitter train-pool prefixes, prompted with the annotation guide. Only public data is sent. Production conversations never go to an external service.
- **Validation.** Each label is validated against human labels on dev (precision, recall, intervals). Labels that fail are trained from Bitext only, or from a separate human-labeled train-pool batch; dev labels are never training data.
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
- Human and teacher labels are at the business-label level, because labeling 27+ intents per item costs too much annotation time.
- The cost of this choice: a change to the account's label set requires retraining, which takes minutes. A declared label set makes that acceptable.
- Two optional experiments, adopted only if they win on dev: an intent-level head, and a cross-encoder over (text, label text) with label-text augmentation.

**Generalization** to unseen intents or renamed labels is measured (Bitext `unseen_test`, renamed-label tests) for `zero_shot` and for the optional experiments. It is not a v1 claim.

### Calibration and decision

- **Method.** Platt scaling per label (shared slope, optional per-label intercept), fitted on the **human-labeled Twitter dev set only**; Bitext score distributions differ too much. Temperature scaling alone cannot move which scores cross 0.5, so it is not used. Isotonic regression is an option only once dev has well over 200 positives.
- **Cross-fitting.** 5 folds over dev threads. Every dev metric, including the gate, uses out-of-fold calibrated scores.
- **Operating point.** For each label, the threshold is the one with the highest coverage whose **lower 95% bound** of shown-suggestion precision is ≥ the target (0.8). It is mapped to 0.5 in the returned score. A label that cannot reach the target is disabled (always 0), and this is reported.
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
- **Evaluation.** Human blind review on a fixed case set: base model vs. base + retrieval.
- **SFT and DPO/KTO.** SFT is considered only if retrieval is stable and SFT shows an independent gain. DPO/KTO wait for reliable, independently validated preference data.

**M4.** Optional proxy experiment (F6).

## 6. Data pools

Pools are assigned deterministically by `configs/pools.yaml` (thread-ID hash, in-domain and held-out company lists, a time cut) **before any sampling**, including the Spike 2 sample.

| Pool | Content | Used for | Never used for |
|---|---|---|---|
| **train** | Bitext train split; Twitter train-pool threads (teacher-labeled); later, finalized production conversations | fitting models | evaluation |
| **dev** | Bitext dev split; human-labeled Twitter dev set, including the Spike 2 sample | every choice: family, hyperparameters, calibration, operating point, teacher validation, promotion gate | milestone claims |
| **simulation** | Twitter threads reserved for replay through Chatwoot | pipeline and load tests | training, evaluation claims |
| **frozen test** | human-labeled Twitter test set (one prefix per thread, blind); Bitext test and unseen-intent splits | **milestone reports only**, each read logged in the [test-read ledger](roadmap.md#test-set-reads) | everything else |

**Assignment and leakage**
- Pools are assigned by thread or conversation, then **checked by near-duplicate cluster**. If any member of a cluster falls in the test pool, the whole cluster leaves the other pools. A failed check fails the job.
- Twitter test also holds out some in-domain companies entirely. Threads started after a time cut go only to dev or test. The data spans only a few weeks, so this is a "later period", not a long-term time split.

**Restrictions on the teacher**
- The teacher labels train-pool text only.
- The teacher's predictions on dev are used only to validate it against human labels. They never become training data.
- The teacher never sees test text.

**Simulated and replayed feedback**
- Simulated agents take their labels from teacher or human labels of simulation-pool threads, **never from the model's own suggestions** (that would be self-training).
- Test threads are never replayed.

## 7. Evaluation and gate

**Metrics**
- Precision of shown suggestions; coverage, reported over all conversations **and** over conversations with ≥ 1 applicable label; recall@3; zero-suggestion correctness; calibration near the operating point; per-label support.
- Slices: in-domain vs. out-of-domain (false-positive rate). Priority accuracy against the independent set (phase 2).
- precision@3 is defined over **shown** suggestions only (denominator = number shown; conversations with zero shown are counted in coverage).
- Uncertainty: bootstrap that **resamples threads**, not prefixes. 95% intervals in every results table.
- Per-label metrics enter decisions only for labels with ≥ 30 positives in the set. Others are reported descriptively.

**Gate: non-inferiority, on dev.** δ is fixed before any data is seen. A challenger is promoted if all four conditions hold:
- **(a) Precision.** The 95% lower bound of the paired, thread-level bootstrap difference in shown-suggestion precision (challenger − champion), on out-of-fold dev scores, is above −δ, with δ = 0.05.
- **(b) Coverage.** The same test for coverage, with δ_c = 0.05.
- **(c) Failure tests.** The templated failure-mode tests pass.
- **(d) Latency.** Latency stays within the envelope.

**How to read the gate.** Passing means "no regression larger than 5 points was detected". It does not mean the challenger is better.
- Spike 3 estimates the interval width that dev supports. If the width exceeds δ, either dev grows or δ is relaxed and the README says so.
- Dev is reused across cycles. The number of gate evaluations on dev is logged, and each cycle adds a small batch of newly human-labeled items when available.

**Milestone report.** The frozen test set is evaluated once per milestone, for the champion and all baselines, with an entry in the test-read ledger. It never changes a decision taken in that milestone.

## 8. Serving and operational metrics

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

Also monitored: latency per stage, error rate, spool backlog and dropped prediction rows, **Path B match rate** and ambiguous-match rate, **zero-suggestion rate**.

## 10. Security and privacy

- S1/S2: bearer token. S3: HMAC-SHA256 over `"<timestamp>.<raw body>"`, verified on the raw bytes before parsing; stale timestamps rejected; de-duplication on delivery ID. S4: a dedicated user token with minimum role.
- PII masked before data enters curated zones. Raw transcripts in operational tables have a retention period.
- Production text never leaves the deployment. The teacher job runs only on the public Twitter dataset.
- Recorded fixtures are redacted (tokens, secrets) before they enter the repository.
- Single-account assumption is enforced: requests are rejected if the configured account does not match webhook payloads.

## 11. Open questions

1. Can the S1 transcript be rebuilt exactly from S4, do activity messages identify the actor of a label change, can suggestions be triggered programmatically? Spike S1b.
2. Evaluation company list, label set, per-label prevalence, teacher quality per label: Spike 2.
3. Achievable precision/coverage operating point and dev interval width: Spike 3.
4. Serving envelope against the fixed target: Spike 4.
5. Whether the Copilot accept-button issue reproduces with realistic latency (upstream report or not).
6. Upstream: propose passing `conversation_id` (and account ID) in the S1 `state`. This would make Path B exact and enable multi-account use.
