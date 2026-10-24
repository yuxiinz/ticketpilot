# Roadmap

Single developer, part-time, with coding agents. Deadlines are tied to **scope**, and experiments may end in negative results. Task IDs refer to [implementation-plan.md](implementation-plan.md).

| Phase | Target | Milestones | Deliverable |
|---|---|---|---|
| 0 | Oct 21–24 | A, S1b | Chatwoot v4.19.0 shows suggestions from TicketPilot (keyword baseline); one-command setup; feedback attribution questions answered |
| 1 | Oct 24 – Nov 5 | B, C, D | Spark pipelines with pools and leakage checks; Spike 2 decisions; human dev and frozen test sets; teacher-labeled training data; `keyword` / `tfidf_lr` / `zero_shot` / `encoder_multilabel` compared with intervals; milestone report 1 |
| 2 | Nov | E | Registry and gate; serving envelope; feedback loop (observed + inferred); replay through Chatwoot; one retraining rehearsal; LLM reference comparison |
| 3 | Nov – Dec 9 | G | Rule-based routing; Help Center-grounded drafts with human review; Big Data final presentation |
| — | after | H | Optional experiments, including a real deployment if a suitable account appears |

## Status

- [x] Design v1 → review 1 → design v2 → review 2 → design v3
- [x] Raw data in place (Twitter, Bitext)
- [x] Spike S1: integration verified on Chatwoot v4.19.0 CE
- [ ] Spike S1b
- [ ] Milestone A

## Test-set reads

Every read of a frozen test set is logged here (the D1 guard appends a line). A read never changes a decision taken in the same milestone.

| Date | Milestone | Test set (version, hash) | Models evaluated | Report |
|---|---|---|---|---|
| — | — | — | — | — |

## Decisions log

"R1 #n" and "R2 Xn" refer to the items of review 1 and review 2.

| Date | Decision | Why |
|---|---|---|
| 2026-10-20 | Build on Chatwoot rather than a standalone app | real constraints and feedback; Service Cloud-like domain |
| 2026-10-20 | Integrate only through existing surfaces (S1–S4) | zero-fork adoption |
| 2026-10-20 | Walking skeleton before model quality | interfaces and measurement are the main risks |
| 2026-10-20 | Python 3.11 + PySpark 3.5 | PySpark 3.5 does not build on 3.13 |
| 2026-10-20 | Project does not depend on upstream merges | merges are a bonus |
| 2026-10-21 | Pin Chatwoot v4.19.0 CE, verified by Spike 1 | first release with the classifier and conditions; classifier is not a premium feature (R1 #1) |
| 2026-10-21 | Configure Chatwoot through `InstallationConfig` rows, not env vars | Spike 1: env vars ignored after `db:chatwoot_prepare` seeds empty rows |
| 2026-10-21 | AI conditions unsupported in v1; answer with HTTP 422 | Spike 1: an error is "unmet" for both operators, while 0 makes "does not detect" fire (R1 #8) |
| 2026-10-21 | Priority is a documented heuristic in v1 | no independent labels; UI ignores confidence (R1 #7) |
| 2026-10-21 | Declared label set, name-only labels as the default case; generalization is measured, not promised | R1 #4; Spike 1: descriptions are omitted when empty |
| 2026-10-21 | Separate probability from display decision; calibration with an intercept | temperature scaling cannot move the 0.5 boundary (R1 #5) |
| 2026-10-21 | Data pools with cluster-level leakage checks; decision-time prefixes | R1 #3 |
| 2026-10-21 | Annotation guide, double labeling, bootstrap intervals | R1 #6 |
| 2026-10-21 | Feedback: observed (Path A) vs. inferred with confidence (Path B); unapplied suggestions are "unknown"; `raw_hash` on unmasked text | R1 #2; dismissals are not visible to the server |
| 2026-10-21 | Remove the 2% holdout; use a blind human-labeled test set as the unbiased reference | suggestions are on demand; empty answers would be visible to agents (R1 #2) |
| 2026-10-21 | Replace segmentation-with-MIL by simple input views; MIL optional | no multi-instance training data; noisy-OR length bias (R1 #9) |
| 2026-10-21 | M2 = configured mapping with no-override; bandit only in simulation; no IPS claims from shadow logs | R1 #10 |
| 2026-10-21 | M3 knowledge from Help Center articles; Twitter not a resolution corpus; SFT and DPO/KTO deferred | R1 #11, #12 |
| 2026-10-21 | M4 demoted to an optional proxy experiment | R1 #13 |
| 2026-10-21 | Single deployment, single account in v1 | S1 carries no tenant identity (R1 #14) |
| 2026-10-21 | Deadlines bound to scope; negative results are valid deliverables | R1 #15 |
| 2026-10-21 | Measure a serving envelope before optimizing | R1 #16 |
| 2026-10-21 | Record real traffic before writing contracts; HMAC, delivery de-duplication, idempotent writes with state re-read | R1 #17; Spike 1 |
| 2026-10-21 | Two label layers (intents vs. business labels) with a configured mapping; M3 uses labels only as a soft ranking signal | R1 #18 |
| 2026-10-21 | No placeholder services; local Parquet before MinIO; durable spool for prediction logs | R1 #19 (partially accepted: names and packages are still reserved) |
| 2026-10-21 | Narrow README positioning | R1 #20 (partially accepted) |
| 2026-10-21 | Three evaluation layers: dev for every choice and the gate; frozen test only at milestones with a read ledger; replay supplementary | R2 B1, M11 |
| 2026-10-21 | Evaluation domain = retail / e-commerce companies; other companies only measure false positives; test size derived from prevalence; `complaint` dropped | R2 H1 |
| 2026-10-21 | Teacher labeling of the Twitter train pool is the default training path, validated per label on dev | R2 H2, M3 |
| 2026-10-21 | Add `zero_shot` and offline `llm_reference` baselines | R2 H3 |
| 2026-10-21 | Gate = non-inferiority with δ = 0.05 fixed in advance, paired thread-level bootstrap | R2 H4 (v2 wording was inverted and circular) |
| 2026-10-21 | Phase 1 cut to the evidence needed by Nov 5; registry, serving grid, feedback loop move to phase 2 | R2 H5 |
| 2026-10-21 | A second human annotator for 60–100 items; fallback reported as human–LLM agreement, not κ | R2 H6 |
| 2026-10-21 | Path B: time-window join as primary, transcript hash as a check if S1b shows exact rebuild; `conversation_key` over three messages; match rate monitored | R2 M1 |
| 2026-10-21 | No label-adding automation rules by convention; `label_source = automation` if identifiable | R2 M2; Spike 1 shows identical payloads |
| 2026-10-21 | Main M1 model = encoder with a multi-label head over business labels; cross-encoder and intent head become optional experiments | R2 M4 |
| 2026-10-21 | Unmapped labels return 0 and raise an alert | R2 M5 |
| 2026-10-21 | Remove the abstention flag; monitor the zero-suggestion rate | R2 M6 |
| 2026-10-21 | Calibrate on Twitter dev only, cross-fitted Platt; operating point on the lower precision bound | R2 M7 |
| 2026-10-21 | Deterministic pool config before any sampling; Spike 2 samples from dev | R2 M8 |
| 2026-10-21 | Latency target fixed before measuring (p95 ≤ 2 s, ≤ 5 concurrent); coverage also over applicable conversations | R2 M9 |
| 2026-10-21 | Retraining on simulated feedback is a pipeline rehearsal; simulated labels come from teacher/human labels | R2 M10 |
| 2026-10-21 | Bitext leader clustering; embedding check only for labeled sets vs. training data | R2 M12 |
| 2026-10-21 | Spike S1b re-test (hash rebuild, actor, programmatic trigger, HMAC on raw body, description payload, label-suggestion timing); redacted fixtures | R2 M1, M2, M10, L1–L6 |
| 2026-10-21 | Drop the planned deployment on the author's site; replay through Chatwoot is the end-to-end evidence; a real deployment is optional (H8) | R2 L10; the site has almost no support traffic |

**Superseded** (kept for history):
- "2% label-suggestion holdout" (replaced 2026-10-21)
- "MIL as the M1 variant" (replaced 2026-10-21)
- "all later services reserved as Compose profiles" (replaced by reserved names only)
- v2's "model choice on the frozen test set" (replaced by dev selection; R2 B1)
- v2's "cross-encoder as the main M1 model" (replaced by `encoder_multilabel`; R2 M4)
- v2's "three input views compared in phase 1" (one view in phase 1)
- v2's "δ set from observed interval widths" (fixed in advance; R2 H4)
- v2's "~300-item test set" (sized from prevalence; R2 H1)
- v2's "Twitter training labels only if the gap exceeds 30 points" (teacher labels by default; R2 H2)
- v2's `abstained` field (R2 M6)
- v2's "small real deployment on the author's site" (now optional H8)
