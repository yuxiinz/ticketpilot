# Spikes

Time-boxed experiments that decide open design questions before code is written for them. Each has a question, prerequisites, a procedure, and **decision rules fixed in advance**. Results go in `spikes/<id>/RESULTS.md` and decisions in [roadmap.md](roadmap.md#decisions-log).

| Spike | Question | Status | Blocks |
|---|---|---|---|
| S1 | Does Chatwoot v4.19.0 CE call our endpoints, and what exactly does it send? | **done** ([results](../spikes/s1-integration/RESULTS.md)) | everything |
| S1b | Can display behavior, feedback attribution and replay be verified? | after S2a; T15 before D1/D4 completion, rest before E4 | display policy; Path B, `label_source`, replay driver |
| S2a | Does a student trained on teacher labels beat a training-free baseline on real in-domain conversations (against reference-panel labels), and is the label set workable? | **next** (phase 0) | B2, B4, milestones C and D |
| S2b | How well do the two reference-panel models agree, which labels pass teacher validation, and which label set and company list are frozen? | phase 1, after B4 | C1, C2 |
| S3 | What operating point is achievable, and how wide are dev intervals? | in D4, on the full dev set | calibration, gate δ check |
| S4 | Does CPU serving meet the fixed latency target? | phase 1 (3 cells), phase 2 (full) | serving design |
| S5 | Does retrieval over Help Center articles improve drafts over the base model (judged by the reference panel)? | before phase 3 | M3 design, SFT decision |
| S6 | Does a learned router beat the configured mapping in a simulation that models what the mapping cannot? | before phase 3 | M2 design |
| S7 | Does a constructed company shift degrade M1 measurably on reference labels, and how many labels does retraining need to recover? | phase 2, after D5 | E9 |
| S8 | Which agent-facing text (AGENTS.md, package READMEs, pointers to docs) changes what a coding agent produces, once mechanical rules are checks? | pre-registered ([plan](../spikes/s8-instruction-ablation/PREREGISTRATION.md)); runs when approved | which agent instructions are kept |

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

**When:** after S2a. T15 must finish before D1/D4 can claim display parity; the remaining feedback checks finish before E4–E8. S2a's threshold-free model comparison does not depend on T15.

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
| T15 | Inspect the pinned client's label filtering/sorting; record requests and UI results with > 3 passing labels, a boundary score of 0.5, tied scores and an already-applied label | freeze candidate/top-3/tie behavior in redacted fixtures for the shared display policy; if not reproducible, D1/D4 display parity remains incomplete rather than assuming a tie rule |
| T6b | Repeat the T6 "does not detect" + `no` cell with answer logging | confirms the 03:21 result; the 03:26 run was ambiguous |
| T5b | Send a draft unchanged / edit then send / discard | records the `message_created` traces for M3 outcome inference (not blocking) |

**Output:** an updated `RESULTS.md`, a refreshed recording with a SHA-256, and redacted fixtures.

## S2a: Model feasibility (phase 0)

**Question.** Before the data engineering of milestone B, does the core claim hold on a small sample? Specifically: does a student trained on teacher labels beat `zero_shot` on real in-domain conversations, does the teacher agree well enough with the reference panel, and does the label set cover the requests? (In v3, Spike 2 validated the teacher but never trained on teacher labels, so the distillation claim would first have been tested in D2/D3, after the Spark pipelines were built.) Since DOC2 there is no human annotation: the reference is the LLM panel of [data.md](data.md) §3, and every result is agreement with that panel.

**Tools and time box.** pandas and a notebook in `spikes/s2a-feasibility/`; nothing in `src/` depends on it. The notebook uses B0's common access boundary. Time box: 2 days after prerequisites.

**Prerequisites (all before the first sample is drawn):**
1. `configs/pools.yaml` v1 written with the rules in [data.md](data.md) §5 (test-only companies drawn, later-period cut computed from timestamps only), then **frozen**. The assignment is computed in pandas with the exact hash in [interfaces.md](interfaces.md) §2; B2 must reproduce it.
2. Candidate in-domain company list ([data.md](data.md) §1).
3. Taxonomy, label mapping and annotation guide v0; teacher prompt v0; panel prompt v0 and `configs/reference.yaml` (panel models from two providers, neither the teacher's model).
4. Model choices fixed before any result is seen: the `zero_shot` NLI model, the encoder, and the training recipe in step 5.
5. B0 build/audit guard ready; duplicate-check config fixed before processing test text. Sampling must pass thread and configured duplicate checks; a spike is not exempt from leakage isolation.

**Procedure**
1. Parse the full Twitter file as CSV through the restricted build path and build threads/prefixes with the rules in [data.md](data.md) §3 and §5. Development receives only permitted train/dev candidates and audit summaries, never test records.
2. **Evaluation sample E** (dev pool; it becomes part of dev):
   - 120 prefixes from in-domain threads: at most 30 from AmazonHelp, the rest in proportion to thread counts over the other in-domain companies;
   - 30 prefixes from out-of-domain threads;
   - one prefix per thread. Test-only companies are never sampled, because all their threads are in test.
3. The **reference panel** labels E, each member independently, before any teacher or model output exists. Consensus follows [data.md](data.md) §3: disagreements are masked.
4. **Training sample T** (train pool): about 2,000 prefixes, in-domain plus about 15% out-of-domain, labeled by the teacher. The teacher also labels E, for validation only.
5. Models:
   - `zero_shot` (no training);
   - `tfidf_lr` (default regularization) and `encoder_multilabel` trained on T. The encoder uses the base model and `max_length` of `configs/m1_triage.yaml`, with early stopping on a 10% split of its own training data (teacher labels, never E) and at most 10 epochs;
   - `tfidf_lr` on Bitext only. This is recorded, not used as a rule; it shows what the Bitext data alone is worth.
6. **Learning curve (coarse):** both trained families on nested random subsets of T with 250, 500, 1,000 and 2,000 prefixes, one seed. Used only for R3.
7. Score on the 120 in-domain items of E against the reference labels (agreed labels only). Items marked insufficient information are excluded and counted separately.
   - Models that output scores: micro-AUPRC (all agreed item–label pairs pooled); per-label AUPRC is descriptive.
   - The teacher outputs labels, not scores: micro precision and recall, plotted as a point next to the models' precision–recall curves; per-label values are descriptive.
   - Out-of-domain items: the teacher's false-positive rate and the models' score distributions, descriptive.
   - Intervals: bootstrap over items (one prefix per thread, so items are threads), 2,000 resamples, paired for differences between models.

**Measure:** coverage and per-label prevalence (in-domain, reference labels); the share of prefixes with no label and with ≥ 2 labels; panel agreement (inter-model κ, positive agreement, masked share) per label; teacher precision and recall (micro and per label); micro-AUPRC per family; the learning curve; teacher and panel tokens and cost.

**Decision rules (applied in order)**

| # | Measurement | Rule |
|---|---|---|
| R0 | In-domain coverage (reference labels) < 50% | revise the label set from the most frequent uncovered requests before interpreting any model result; re-run the panel on E for the changed labels and re-run the teacher |
| R1 | Teacher micro precision ≥ 0.85 and micro recall ≥ 0.60 against the reference labels | the teacher is usable; go to R2. Otherwise revise the guide and both prompts once (v1) from the disagreements and re-run the panel and the teacher on E. If it still fails, go to R4 |
| R2 | Lower bound of the paired 95% interval of micro-AUPRC (encoder − `zero_shot`) > 0 | distillation is viable; the plan proceeds |
| R3 | R1 passed, R2 failed | if the curve is still rising (the 2,000 point exceeds the 1,000 point by ≥ 0.02 micro-AUPRC; a point estimate, since E is too small for a paired test here): C2 labels more (4,000 or more) and the plan proceeds. If the curve is flat, data volume is not the cause: record it as a risk; `zero_shot` may become the shipped model, which is a valid negative result |
| R4 | R1 failed after the revision | if the failures concentrate in a few labels or companies: merge or drop those labels, or move those companies to the out-of-domain slice, and repeat steps 2–7 for the changed part on new dev-pool items. If the failure is broad: M1 trains on Bitext only and the domain gap is reported as the main result (dev data is never used for training) |

Raw agreement is not used. At a prevalence of 15%, answering "no" everywhere already agrees on 85% of item–label pairs.

**Output:** `spikes/s2a-feasibility/RESULTS.md` (every number with its interval) and the decision in [roadmap.md](roadmap.md#decisions-log).
- E's reference labels are stored under `data/labeled/twitter_dev/` with panel model IDs, prompt hash and guide version. They join the dev set in C1, and the panel re-labels any label whose definition changes later.
- T's teacher labels may be imported into C2's dataset only if C2 uses the same prompt hash and guide version; otherwise they are discarded.
- The thread IDs and pools of E and T are kept, so that B2's pool assignment can be checked against them.

## S2b: Panel agreement and freeze (phase 1)

**Prerequisites:** S2a passed R1 (directly or after its revision); B4's teacher and reference-labeling jobs.

**Procedure**
1. Panel agreement per label on E (and on the full dev set after C1): inter-model κ, positive agreement and masked share.
2. Teacher precision and recall per label on E, against the reference labels. Optionally, a local 7–8B model is compared as a cheaper teacher.
3. Per-label acceptance is re-checked on the full dev set after C1, before C2 runs.

**Measure:** κ and positive agreement per label between the panel members, with bootstrap intervals; teacher precision and recall per label; the multi-request share (prefixes that raise requests for ≥ 2 labels); coverage per company.

**Decision rules**

| Measurement | Rule |
|---|---|
| Panel κ < 0.6 for a label | rewrite or merge that label, then re-check on 30 new dev-pool items. A label the two members cannot agree on is too vague to evaluate |
| Teacher precision ≥ 0.85 and recall ≥ 0.6 for a label | that label is trained from teacher labels; otherwise from Bitext only, and the label is flagged |
| Teacher fails for more than half of the labels | revise the prompt once if S2a did not already; if it still fails, M1 trains on Bitext only, and the domain gap is reported as the main result (dev data is never used for training) |
| Test size n = ⌈30 / p_min⌉ > 500 (agreed-positive prevalence from S2a) | labels below the needed prevalence are reported descriptively only, or merged |
| Multi-request share < 10% | no segmentation work in v1 |
| In-domain company list | companies whose sampled coverage is far below the others are moved to the out-of-domain slice (this moves no thread between pools) |

**Output:** `spikes/s2b-agreement/RESULTS.md`; the label set and `in_domain_companies` are frozen.

## S3: Operating point

**Procedure:** use architecture.md §4's nested dev procedure: 5 outer grouped folds; fit calibration and select thresholds/disabled labels only within each outer fold's remainder, using inner cross-fitting. Apply the frozen policy to that outer fold. Base-model weights never use dev labels. Use the shared candidate/cutoff/top-3 policy verified by T15; plot outer-fold shown-precision vs. coverage (over conversations with ≥ 1 applicable label) and bootstrap by thread. Log fold/policy hashes and support; the all-dev release refit has separate artifacts and is not evaluation evidence.

**Decision rules:**
- **Operating point.** Search configured threshold vectors for maximum coverage subject to each enabled label's lower 95% shown-precision bound being ≥ 0.8, with top-3 competition included. Search runs only inside fitting folds; insufficient support or undefined precision disables the label. Report held-out results separately from the fitting constraint.
- **If that coverage is < 20% for most labels.** Add teacher-labeled data, or narrow the label set, before building more serving features.
- **If the expected half-width of the gate's paired interval is > δ (0.05).** Enlarge dev with more reference-labeled items (cheap), or relax δ and state it in the README.

## S4: Serving envelope

**Target (fixed before measuring):** label suggestions p95 ≤ 2 s on 4 vCPU, up to 5 concurrent requests; hard limit 15 s (Chatwoot timeout).

**Procedure:** `encoder_multilabel` on CPU, `max_length` {128, 256, 512} × concurrency {1, 5}; record p50/p95 latency and memory. Phase 1 measures (256, 1), (256, 5), (512, 5). The full grid and the Pareto front come in phase 2.

**Decision rules:**
- **Target met at 256 tokens with concurrency 5.** v1 uses 256 tokens.
- **Target missed.** Try ONNX / INT8 / a smaller encoder before shortening the input.
- **Even the smallest option misses the target.** The target is revised and the README says so.

## S5: Grounded drafts (before phase 3)

**Procedure:** 25 real-style cases with known answers in a small Help Center; base local LLM vs. base + retrieval; blind review by the two reference-panel models with randomized order (correctness, completeness, actionability, unsupported claims), reported as LLM judgment with inter-judge agreement. No human review (DOC2).
**Decision rules:** retrieval is adopted if it improves correctness without raising unsupported claims. SFT is considered only if errors are about style or format rather than missing knowledge.

## S6: Routing (before phase 3)

**Procedure:**
- A simulator with teams and an intent→team ground truth.
- It explicitly models what a fixed mapping cannot see: per-team capability that varies by intent, and changing load.
- Compare round-robin, the configured mapping using M1 output, and the upper bound using true labels.

**Decision rules:** if mapping is within 2 points of the upper bound on reassignment rate, no learned router is built. A bandit is evaluated only in the simulator and only for the modeled unknowns.

**Deployment check (G1, separate from simulator quality).** Inspect and exercise the pinned Chatwoot API for atomic conditional assignment. Force a human assignment between a state read and attempted write, and verify it is preserved by the server-side precondition. Also exercise ambiguous write outcomes before retries. If no supported atomic operation exists, routing remains suggestion-only; local locks and a second GET do not qualify. Do not modify Chatwoot to satisfy this check. Simulator success does not authorize unconditional assignments.

## S7: Controlled company shift (phase 2)

**Question.** The public 2017 data contains no real agent feedback, so a retraining cycle driven by simulated feedback cannot show that a model improved. A constructed shift can, if its effect is measured on reference labels that the loop did not produce. Does a model trained only on UK grocery retailers lose measurable quality on Amazon conversations, and how many Amazon labels does retraining need to recover?

**When:** offline, after D5. Its result decides what E9 is.

**Prerequisites**
- Source companies: the UK grocers Tesco, sainsburys, Morrisons, AldiUK and marksandspencer, minus any test-only company. Target: AmazonHelp.
- At least 1,000 teacher-labeled train-pool prefixes from the source companies and 1,000 from the target (an extra teacher batch if C2 has fewer).
- An Amazon slice in dev large enough that the expected half-width of the paired micro-AUPRC difference (estimated as in S3) is ≤ 0.05. Otherwise more Amazon dev-pool items are reference-labeled first.

**Procedure** (training recipe of D3; train-pool threads only)
1. Model A ("before"): `encoder_multilabel` trained on 1,000 source prefixes.
2. Model B (reference, same size): 500 source and 500 target prefixes.
3. Recovery models C_k: A's training data plus k target prefixes, k ∈ {100, 250, 500, 1,000}, 3 subset seeds each.
4. Evaluate all models on dev: the Amazon slice (primary) and the grocery slice (control, reported).

**Metrics:** micro-AUPRC (primary, threshold-free); shown precision and coverage at each model's own cross-fitted operating point (secondary). Paired thread-level bootstrap, 95% intervals.

**Decision rules**

| Measurement | Rule |
|---|---|
| Drop = micro-AUPRC(B) − micro-AUPRC(A) on the Amazon slice; lower 95% bound > 0 and point estimate ≥ 0.05 | the shift is measurable: E9 runs the controlled-shift demonstration |
| Otherwise | report that the labels transfer across these retailers (with intervals); E9 stays a pipeline rehearsal |
| Recovery (only if the drop is measurable) | report the smallest k whose paired difference to B on the Amazon slice has a lower 95% bound above −0.05 (the gate's δ) |

**Claim rule.** In E9 the Amazon conversations come from the simulation pool, through the feedback loop. Its result may be reported only in this form: "under a constructed company shift, with simulated-agent labels taken from validated teacher labels, retraining on N loop-collected conversations moved Amazon-slice micro-AUPRC from X [CI] to Y [CI]". It is not evidence that real agent feedback improves models ([architecture.md](architecture.md) principle 11). Headline numbers come from the milestone report 2 test read (E12).

**Output:** `spikes/s7-company-shift/RESULTS.md`.
