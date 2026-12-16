# Roadmap

Single developer, part-time, with coding agents. Deadlines are tied to **scope**, and experiments may end in negative results. Task IDs refer to [implementation-plan.md](implementation-plan.md).

| Phase | Target | Milestones | Deliverable |
|---|---|---|---|
| 0 | Oct 21–27 | A, B0, S2a | Chatwoot v4.19.0 shows suggestions from TicketPilot (keyword baseline); one-command setup; access guard before sampling; S2a feasibility decision |
| 1 | Oct 27 – Nov 5 | B (remaining tasks incl. S2b), C, D, S1b T15 | Spark pipelines and sealed leakage indexes; reference-labeled dev/frozen test sets; teacher data; family comparisons with fold-isolated decision policies; learning curve; display parity; milestone report 1 |
| 2 | Nov | remaining S1b checks (before E4), E, S7 | Complete-bundle registry/gate; serving envelope; recoverable feedback loop with masked targets and revisions; replay; S7 and retraining demonstration or rehearsal; milestone report 2 |
| 3 | Nov – Dec 9 | G | Routing proposals (automatic writes only if conditional API verified); Help Center-grounded drafts with panel review; Big Data final presentation |
| — | after | H | Optional experiments, including a real deployment if a suitable account appears |

Dates above are the original targets, not completion claims. DOC1 changes dependencies; unfinished work is tracked below rather than marked complete because a target date passed.

## Status

- [x] Design v1 → review 1 → design v2 → review 2 → design v3 → design v3.1 (author proposals P1–P3)
- [x] Design v3.2 / DOC1: evaluation, feedback, access, release, recovery and routing contracts aligned (2026-10-30; documentation only)
- [x] Design v3.3 / DOC2: no human annotation; an independent two-LLM reference panel labels dev, test and the priority set (2026-12-14; documentation only)
- [x] Raw data in place (Twitter, Bitext)
- [x] Spike S1: integration verified on Chatwoot v4.19.0 CE
- [ ] Spike S2a
- [x] B0 access guard (2026-12-14): `eval/access.py` build/freeze, audit and `--milestone` report modes; sealed indexes; append-only access ledger and freeze registry under `data/audit/`; test-read rows written here before any read
- [x] B1 shared ETL (2026-12-14): `etl/common.py` local Spark session (PySpark 3.5), leakage checker (thread ID + near-duplicate cluster; non-test threads sharing a cluster with test are excluded, other conflicts fail the job), dataset manifest writer, sealed fingerprint-index writer through the B0 guard
- [x] B3 Bitext ETL (2026-12-15): `etl/bitext.py` (plain Python through the B0 guard), `configs/bitext.yaml` and `configs/leakage.yaml` v1, preprocessing v2 (`[ENTITY]` for other placeholders). Run at b33fa88 on the full file (26,872 rows): train 19,157, dev 2,390, test 2,337, unseen_test 2,949; 39 seen items excluded as near-duplicates of held-out items; largest cluster 55 items. Frozen `bitext_test@1` and `bitext_unseen_test@1` (exact + MinHash-LSH sealed indexes); the Bitext embedding index moves to C1
- [ ] Milestone A (A0 done 2026-12-14: public GitHub repository `yuxiinz/ticketpilot`; A1 done 2026-12-14: `make test` and CI pass; A2 done 2026-12-14: S1 contract, redacted Spike 1 fixtures, secret scan; A3 done 2026-12-14: shared normalization, masks, hashes, `full_truncated`; A4 done 2026-12-14: tp-api S1 endpoint with keyword baseline, heuristic priority, 422 for conditions, fail-safe zeros; A5 2026-12-15: `infra/` Compose (Chatwoot v4.19.0-ce, tp-api, tp-db), `make up` / `make setup-chatwoot`; verified locally that Chatwoot's classifier service calls tp-api `/v1/systemone` (200) for labels and priority; webhook deliveries get 404 until phase 2; the UI screenshot is the author's step)
- [ ] Spike S1b
- [x] Spike S8: instruction ablation (run 2026-12-14; rule keeps B, domain-only; applied to `AGENTS.md` and the package READMEs)

## Test-set reads

Every read of a frozen test set is logged here by the B0 guard, reused by D1. The guard appends the entry before opening data and retains it on failure; the report/result status is filled afterward. Models and milestone are declared before the read, and a read never changes a decision taken in that milestone. Build/freeze and index-only audits have a separate append-only access ledger under `data/audit/` (data.md §5); they do not open frozen files or produce test metrics. DOC1 did not access any test data.

| Date | Milestone | Test set (version, hash) | Models evaluated | Report |
|---|---|---|---|---|
| — | — | — | — | — |

## Decisions log

"R1 #n" and "R2 Xn" refer to the items of review 1 and review 2. "P1"–"P3" refer to the author's proposals of 2026-10-23: a model-feasibility check before the data pipelines (P1), a learning curve for teacher volume (P2), and a simulated distribution shift (P3).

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
| 2026-10-23 | Split Spike 2 into S2a (model feasibility: pandas, before the data pipelines, author only) and S2b (agreement and freeze); S2a trains students on teacher labels and compares them with `zero_shot` | v3's Spike 2 never trained on teacher labels, so the distillation claim would first have been tested in D2/D3, after the Spark ETL (P1) |
| 2026-10-23 | S2a samples through frozen pools, not an exclusion list; its 150 items join dev | keeps R2 M8; no extra list for every job to honor (P1) |
| 2026-10-23 | S2a judges the teacher by micro precision/recall against the author, not raw agreement; its students train on about 2,000 teacher labels, not 200 | raw agreement is inflated by negatives at low prevalence; 200 labels cannot separate "the method fails" from "too little data" (P1) |
| 2026-10-23 | `pools.yaml` v1: exact hash and assignment order; test-only companies drawn at random under constraints (none with > 10% of volume, none with uncertain domain fit); later-period cut at the 85th percentile of in-domain thread starts; frozen at the first sample | decided before any text is seen; a random draw prevents cherry-picking; test-only companies cannot be inspected, so their fit must not be in doubt; a random date could empty the later period or starve training (P1) |
| 2026-10-23 | D3 adds a learning curve (500–4,000 teacher labels, 3 subset seeds); a rule fixed in advance sets teacher volume | nearly free once C2 exists; sets the C2 volume and prices the "cut to 2,000" fallback (P2) |
| 2026-10-23 | Add Spike S7 (offline controlled company shift, UK grocers → AmazonHelp) after D5; E9 becomes a controlled-shift demonstration if S7 shows a measurable drop, otherwise it stays a rehearsal; milestone report 2 (E12) carries the headline numbers | the 2017 data has no real feedback, so the loop could not otherwise show a measured improvement (P3) |
| 2026-10-23 | Principle 11 refined: a controlled-shift effect may be reported when measured on human labels with paired intervals and with the construction stated; it is still not evidence about real agent feedback | P3 |
| 2026-10-23 | The teacher labels the train and simulation pools (dev only for validation); only simulation-pool threads are replayed; replay conversations reach training only through Path A (`source = replay`) and are excluded from the replay evaluation of models trained on them | resolves a v3 contradiction: simulated agents needed teacher labels on the simulation pool, and Path A replay output was a training candidate while the simulation pool was "never for training" |
| 2026-10-23 | S1b moved off the critical path: after S2a, before E4 | S1b blocks only E4–E8, and each of its checks already has both outcomes decided |
| 2026-10-23 | Phase 0 extended to Oct 27 (A + S2a); phase 1 is Oct 27 – Nov 5 | S2a (2-day time box) moved into phase 0 |
| 2026-10-30 | DOC1 / v3.2: outer-fold isolation covers calibration, thresholds and disabled labels; shared candidate/cutoff/top-3 policy; S1b T15 precedes D1/D4 completion | calibration-only cross-fitting does not isolate threshold selection; offline shown metrics must match the pinned UI policy |
| 2026-10-30 | Feedback targets carry per-label masks, exact-prefix evidence and annotation scope; immutable conversation revisions track reopen and late events | absent/removed labels are not negatives; final labels cannot label earlier prefixes; inferred attribution is not ground truth |
| 2026-10-30 | Move the access guard from D1 to B0 before sampling/construction; build sealed label-free indexes before freeze; later audits return candidate exclusions without opening frozen files | resolves C3's pre-D1 test-access conflict while preserving milestone-only frozen-test reads and fixed pool rules |
| 2026-10-30 | Promote/rollback complete immutable inference bundles; atomic activation, per-request pinning and bundle/question-aware cache | weights alone do not identify predictions; a mapping/calibration/config mismatch must not survive rollback |
| 2026-10-30 | Commit webhook event and work before ACK; leased Postgres workers, bounded retries, revision checks and idempotent derived writes | delivery de-duplication alone does not recover crashes or protect against stale workers; no new broker needed |
| 2026-10-30 | M2 defaults to suggestion-only; automatic writes require G1 verification of server-side atomic preconditions | read-then-write and local locks cannot prevent concurrent human-assignment overwrite; no Chatwoot changes |
| 2026-12-14 | The GitHub repository is public, not private as A0 first planned | portfolio project meant to be shown; data, spike logs, weights and secrets stay out of git through `.gitignore` and a repository-hygiene test |

**Superseded** (kept for history):
- v3.1's guard first implemented in D1, and C3 opening labeled test data for leakage checks (B0 and pre-freeze sealed indexes)
- v3.1's S1b blocking only E4–E8 (T15 also blocks D1/D4 display parity)
- v3.1's read-before-write as sufficient for M2's no-override guarantee (verified atomic preconditions or suggestion-only)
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
- v3's "Spike 2 in phase 1, with `tfidf_lr` on Bitext only and no student trained on teacher labels" (replaced by S2a/S2b; P1)
- v3's "the teacher labels train-pool text only" (now train and simulation pools)
- v3's "the simulation pool is never used for training" (now only through the feedback loop)
- v3's "E9 is always a pipeline rehearsal" (now conditional on S7; P3)
- v3's "phase 0 = A + S1b, Oct 21–24"
| 2026-12-14 | DOC2 / v3.3: no human annotation. Dev, frozen test and the priority set are labeled by an independent reference panel: two LLMs from different providers, neither the teacher's model, labeling blind to each other; per-label consensus, disagreements masked as unknown. S2a/S2b validate the teacher against the panel with unchanged thresholds; S2b measures inter-model agreement instead of human κ; E11's human priority set and S5's human review become panel-labeled; S7's claim rule uses reference labels. Supersedes the 2026-10-21 decisions on double labeling (R1 #6), the blind human-labeled test set (R1 #2) and the second annotator (R2 H6) | human labeling was the slowest and least certain part of phases 0–1 for a single author; the panel is reproducible and costs a few dollars. Cost: metrics become agreement with LLM references, not accuracy against ground truth; shared LLM errors are invisible and agreed-only scoring favors easier items. README states this; panel agreement and masked share are reported with every result. An optional small human audit of the panel stays possible later (H) |
| 2026-12-14 | Mechanical agent rules become checks: pydantic models only in `contracts/`, LLM SDK imports only in `teacher/`, protected paths only in `eval/access.py`, preprocessing only in `text/` (`tests/test_architecture.py`); no external network in tests; Conventional Commits in CI. `AGENTS.md` shrinks from 5,880 to 2,344 bytes and `CLAUDE.md` imports it. `ServingSettings` moves to `contracts/configs.py` (the new check found it). S8 pre-registers an ablation of the remaining text | a check catches a violation every time and tells the agent why; prose costs context in every session and is only followed when read. What text remains is decided by S8's fixed rule, not by preference |
| 2026-12-14 | S8 result applied: `AGENTS.md` keeps only "Evaluation isolation", "Claims", "Chatwoot" and "Data" (2,344 → 1,467 bytes); the intro (docs as source of truth, stop on contradictions) and "How to work" are removed; the `docs/spikes.md` pointer is dropped; package READMEs keep only their title line; `docs/architecture.md` points to the README layout for the reserved packages' responsibility | pre-registered rule ([RESULTS](../spikes/s8-instruction-ablation/RESULTS.md)): medians A 3.5, B 9.0, C 7.0, no hard violations. Cost: under A the stop rule halted every run on real doc and prompt inconsistencies, which the score did not reward; without it an agent may resolve such a contradiction silently. One model, two tasks, three replicates: descriptive, not an interval-backed result |
