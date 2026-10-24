# Spikes

Time-boxed experiments that decide open design questions before code is written for them. Each has a question, prerequisites, a procedure, and **decision rules fixed in advance**. Results go in `spikes/<id>/RESULTS.md` and decisions in [roadmap.md](roadmap.md#decisions-log).

| Spike | Question | Status | Blocks |
|---|---|---|---|
| S1 | Does Chatwoot v4.19.0 CE call our endpoints, and what exactly does it send? | **done** ([results](../spikes/s1-integration/RESULTS.md)) | everything |
| S1b | Can feedback be attributed and replay be driven with what Chatwoot exposes? | next (phase 0) | Path B design, `label_source`, replay driver |
| S2 | Which domain and labels, how well do humans agree, and how good is the teacher per label? | phase 1 | M1 data design, test-set size |
| S3 | What operating point is achievable, and how wide are dev intervals? | after S2 | calibration, gate δ check |
| S4 | Does CPU serving meet the fixed latency target? | phase 1 (3 cells), phase 2 (full) | serving design |
| S5 | Does retrieval over Help Center articles improve drafts over the base model? | before phase 3 | M3 design, SFT decision |
| S6 | Does a learned router beat the configured mapping in a simulation that models what the mapping cannot? | before phase 3 | M2 design |

Not every decision needs a spike. The following were settled by design, without an experiment:
- evaluation layers and the non-inferiority gate;
- the model family list;
- unmapped labels returning 0;
- removing the abstention flag;
- the automation-rule convention.

## S1: Integration (done)

Outcome: S1, S2 and S3 work with no Chatwoot code changes. Findings that changed the design:
- configs are database-only;
- name-only labels arrive without a description field;
- the condition transcript is read at job time;
- webhooks are unordered;
- S2 uses the `developer` role and includes the conversation ID;
- a condition error means "unmet" for both operators;
- automation-added and hand-added labels produce identical webhooks.

## S1b: Integration re-test

**Prerequisites:** the Spike 1 environment.
- The stub is changed to store each request's **raw body bytes** next to the parsed JSON, and to log **its own answer** (mode, scores, status code) for every S1 request.
- An S4 API token is created.

**Procedure and decision rules**

| ID | Check | Decision it drives |
|---|---|---|
| T9 | For 3 recorded label-suggestion requests, rebuild the transcript from `GET /conversations/{id}/messages` with the shared normalizer and compare `raw_hash` | match on all 3 → Path B uses hash checks (`time_window_hash_checked`); otherwise links are time-only with lower confidence, and the mismatch cause is documented |
| T10 | Add a label by hand and by an automation rule; look for activity messages via S4 and webhooks | actor identifiable → `label_source = automation` is set from them; otherwise the "no label-adding automation rules" convention stays mandatory |
| T11 | Find the dashboard endpoint the suggest button calls; call it with an API token | works → the replay driver (E8) triggers real suggestions; otherwise the driver calls `tp-api` S1 directly with transcripts read via S4 and the report says so |
| T12 | Recompute the webhook HMAC from the stored raw body | match → E4 fixtures use raw bodies; mismatch → read Chatwoot's signing code before E4 |
| T13 | Create a label **with** a description and request suggestions | records the description payload shape for the contract |
| T14 | Send 3 customer messages quickly, then click suggest labels | records whether label-suggestion transcripts are read at job time too |
| T6b | Repeat the T6 "does not detect" + `no` cell with answer logging | confirms the 03:21 result; the 03:26 run was ambiguous |
| T5b | Send a draft unchanged / edit then send / discard | records the `message_created` traces for M3 outcome inference (not blocking) |

**Output:** an updated `RESULTS.md`, a refreshed recording with a SHA-256, and redacted fixtures.

## S2: Domain, labels, agreement, teacher

**Prerequisites (all required before sampling):**
1. `configs/pools.yaml` written and the pool assignment run, so the sample comes from the **dev pool** only. The sample later becomes part of dev.
2. Candidate in-domain company list (see [data.md](data.md) §1).
3. Taxonomy, label mapping and annotation guide v0.
4. A second annotator committed for 1–2 hours.

**Procedure**
1. Sample 120 prefixes from in-domain dev-pool threads, stratified by company with AmazonHelp capped. Add 30 from out-of-domain companies.
2. The author labels all 150. The second annotator labels 60–100 of the in-domain items independently. Disagreements are adjudicated.
3. The teacher (hosted LLM; a local 7–8B model as a cheaper alternative) labels the same 150 items with the guide prompt.
4. Train `tfidf_lr` on Bitext only and run `zero_shot`.
5. Score both, and the teacher, on the 150 items with **threshold-free** metrics: per-label AUPRC, and recall@3 on positives, with bootstrap intervals.

**Measure:**
- per-label prevalence (in-domain) and coverage (share of prefixes with ≥ 1 applicable label);
- the share of prefixes where no label applies, and the share with ≥ 2 labels;
- κ and positive agreement per label;
- teacher precision and recall per label;
- AUPRC per family;
- annotation throughput (items per hour).

**Decision rules**

| Measurement | Rule |
|---|---|
| κ < 0.6 for a label | rewrite or merge that label, then re-check on 30 new dev-pool items |
| In-domain coverage < 50% | revise the label set from the most frequent uncovered requests (teacher labels make new labels trainable without Bitext) and repeat steps 2–3 for the changed labels |
| Teacher precision ≥ 0.85 and recall ≥ 0.6 for a label | that label is trained from teacher labels; otherwise from Bitext only (or a separate human-labeled **train-pool** batch if time allows), and the label is flagged |
| Teacher fails for more than half of the labels | revise the prompt once; if it still fails, M1 trains on Bitext only, and the domain gap is reported as the main result (dev data is never used for training) |
| Test size n = ⌈30 / p_min⌉ > 500 | labels below the needed prevalence are reported descriptively only, or merged |
| Multi-request share < 10% | no segmentation work in v1 |
| In-domain company list | companies whose sampled coverage is far below the others are moved to the out-of-domain slice |

The comparison of the Bitext-only model with `zero_shot` is **recorded, not used as a rule**. It shows how much the Bitext data alone is worth.

## S3: Operating point

**Procedure:** on the dev set, cross-fitted Platt calibration (5 folds over threads); plot shown-precision vs. coverage, where coverage is measured over conversations with ≥ 1 applicable label; bootstrap intervals by thread.

**Decision rules:**
- **Operating point.** Per label, use the highest-coverage threshold whose lower 95% precision bound is ≥ 0.8.
- **If that coverage is < 20% for most labels.** Add teacher-labeled data, or narrow the label set, before building more serving features.
- **If the expected half-width of the gate's paired interval is > δ (0.05).** Enlarge dev, or relax δ and state it in the README.

## S4: Serving envelope

**Target (fixed before measuring):** label suggestions p95 ≤ 2 s on 4 vCPU, up to 5 concurrent requests; hard limit 15 s (Chatwoot timeout).

**Procedure:** `encoder_multilabel` on CPU, `max_length` {128, 256, 512} × concurrency {1, 5}; record p50/p95 latency and memory. Phase 1 measures (256, 1), (256, 5), (512, 5). The full grid and the Pareto front come in phase 2.

**Decision rules:**
- **Target met at 256 tokens with concurrency 5.** v1 uses 256 tokens.
- **Target missed.** Try ONNX / INT8 / a smaller encoder before shortening the input.
- **Even the smallest option misses the target.** The target is revised and the README says so.

## S5: Grounded drafts (before phase 3)

**Procedure:** 25 real-style cases with known answers in a small Help Center; base local LLM vs. base + retrieval; blind human review (correctness, completeness, actionability, unsupported claims).
**Decision rules:** retrieval is adopted if it improves correctness without raising unsupported claims. SFT is considered only if errors are about style or format rather than missing knowledge.

## S6: Routing (before phase 3)

**Procedure:**
- A simulator with teams and an intent→team ground truth.
- It explicitly models what a fixed mapping cannot see: per-team capability that varies by intent, and changing load.
- Compare round-robin, the configured mapping using M1 output, and the upper bound using true labels.

**Decision rules:** if mapping is within 2 points of the upper bound on reassignment rate, no learned router is built. A bandit is evaluated only in the simulator and only for the modeled unknowns.
