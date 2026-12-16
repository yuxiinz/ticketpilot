# Data

Raw files are never committed (`data/` is git-ignored). Pool rules and evaluation layers are defined in [architecture.md §6](architecture.md#6-data-pools); this document covers sources, labels, annotation, teacher labeling and splits.

## 1. Sources

### Customer Support on Twitter (real, unlabeled)

| Field | Value |
|---|---|
| Source | Kaggle dataset "Customer Support on Twitter" (ThoughtVector) |
| License | confirm on the Kaggle page and record here before publishing any derived data (reported as CC BY-NC-SA 4.0, non-commercial) |
| Local path | `data/raw/twitter/twcs/twcs.csv` (516,508,641 bytes; SHA-256 prefix `cd297fcfa1bf6f99`) |
| Columns | `tweet_id, author_id, inbound, created_at, text, response_tweet_id, in_response_to_tweet_id` |
| Profile | 2,811,774 tweets (1,537,843 inbound / 1,273,931 outbound); 794,335 thread starts; 108 company accounts; 94% of tweets fall in Oct–Nov 2017 (99% in Oct–Dec). `wc -l` overcounts because tweets contain line breaks, so always parse as CSV. |

**Domain mix.** The largest companies are AmazonHelp (169,840 outbound tweets), AppleSupport, Uber_Support, SpotifyCares, then airlines, telecoms, games and banks. Retail / e-commerce is a minority. A rough keyword count by the second review found that about 23% of sampled first tweets matched any of the example labels. This is a crude proxy, but large enough to shape the design.

**Candidate in-domain companies (retail / e-commerce; refined in S2a and frozen in S2b).** Outbound tweet counts in parentheses:
- AmazonHelp (169,840), Tesco (38,573), sainsburys (19,466), AskTarget (13,218)
- ArgosHelpers (12,174), marksandspencer (11,504), AskPayPal (11,298), Morrisons (10,126)
- AskeBay (9,686), AldiUK (8,114), NikeSupport (3,468), Walmart (2,643), NeweggService (1,079)
- UPSHelp (17,817) is a delivery-only candidate.

AmazonHelp alone is larger than all the others combined, so sampling is stratified by company. All other companies form the **out-of-domain** slice.

**What it is good for:** real, informal, multi-turn customer language; teacher-labeled training data; reference-labeled evaluation; realistic replay traffic; Spark-scale ETL.
**What it is not:** a record of resolved cases. There is no resolution status, and threads often end in "please DM us". It is **not** a knowledge source for M3.

### Bitext Customer Support (labeled, partly synthetic)

| Field | Value |
|---|---|
| Source | `github.com/bitext/customer-support-llm-chatbot-training-dataset` |
| Local path | `data/raw/bitext/Bitext_Sample_Customer_Support_Training_Dataset_27K_responses-v11.csv` |
| License | CDLA-Sharing-1.0 (`data/raw/bitext/LICENSE.txt`) |
| How it was made | natural seed texts expanded with NLG and curated by linguists, so **partly synthetic**; many rows are paraphrases of the same seed |
| Profile | 26,872 rows; 27 intents (all e-commerce: account, order, refund, invoice, delivery, ...); 11 category values in the data (README lists 10 with different names); 2,237 exact duplicate messages; single turns, mean 47 characters, max 92 |

**Used for:** auxiliary training data (converted to label targets through the mapping); the Bitext test and unseen-intent splits.
**Caution:** template paraphrases make Bitext results look much better than real-world performance. Bitext scores are reported only next to Twitter scores.

### Optional: out-of-scope examples

A public out-of-scope set such as CLINC150's OOS split can add negatives. Its license is checked and recorded before use.

### Chatwoot Help Center articles (phase 3)

The account's own reviewed articles are the knowledge source for M3 drafts, with article ID, update time and validity recorded on every passage.

## 2. Label taxonomy and mapping

- **Internal intents:** the 27 Bitext intents, extended during annotation if real conversations show frequent requests outside them. Kept in `configs/taxonomy.yaml` with a version.
- **Business labels** for the modeled retail account:
  - Name-only by default, because that is what Chatwoot sends when labels lack descriptions (Spike 1).
  - Starting candidates: `order`, `shipping`, `refund`, `billing`, `account`.
  - `complaint` is dropped from v1: on Twitter almost every thread is a complaint, so the label carries no information.
  - S2a revises the set from measured coverage, and S2b freezes it. If coverage is low, labels are added from the most frequent uncovered requests (for example `product_availability` or `store_experience`). Bitext is not needed for them, because teacher labels provide the training signal.
- **Mapping** (`configs/label_mapping.yaml`, versioned): business label ↔ internal intents, many-to-many, with an optional description for each business label.
  - It converts Bitext intents into label targets.
  - It defines labels in the annotation guide.
  - It prevents false negatives during sampling.

## 3. Reference labeling (LLM panel)

v1 has **no human annotation** (decision 2026-12-14, DOC2). The Twitter **dev** set, the **frozen test** set and the phase-2 priority set are labeled by an independent **reference panel** of two LLMs. The panel's consensus labels are called **reference labels**. They are the best available reference, **not ground truth**: every reported metric is agreement with the reference panel, and reports say so.

**Guide** (`docs/annotation-guide.md`, v0 written for S2a). The teacher prompt and the panel prompt both follow the same guide, which covers:
- label semantics ("ever raised in the transcript window");
- multi-label rules;
- **none applies**;
- **insufficient information** (excluded from precision, counted separately).

The priority rubric is added in phase 2.

**Panel** (`configs/reference.yaml`, fixed before the first panel call):
- two hosted models from **two different providers**;
- **neither is the teacher's model**. If the teacher shares a provider with a panel model, the report records it as a limitation;
- a panel prompt kept in a separate file from the teacher prompt, temperature 0, with each item's model IDs and prompt hash recorded;
- the members label each item **independently**: neither sees the teacher's, any model's or the other member's output.

**Consensus, per label and item**
- Both members say yes → positive; both say no → negative.
- If they disagree, the label is **unknown** for that item: it is masked (`target_mask = false`) and is excluded from label metrics and negative counts.
- `annotation_scope = complete` only if the members agree on every declared label. `none_applies` requires a complete, all-negative consensus.
- If either member answers **insufficient information**, the item is excluded from precision and counted separately.

**Agreement is reported, never hidden**
- Per label: inter-model Cohen's κ and positive agreement, with bootstrap intervals, named "panel agreement" and never "human agreement".
- The share of masked item–label pairs per label.
- Scoring only agreed labels favors easier items, so every results table states coverage of the reference.

**LLM-independent check.** The panel and the teacher are also scored against Bitext's curated intents, mapped through the label mapping, on the Bitext dev split. Bitext is single-turn and partly synthetic, so this is a descriptive sanity check, not a decision metric.

**Unit and prefix rule**
- The unit is a thread prefix that ends with a customer turn. That is the moment an agent would label.
- Which customer turn ends the prefix is chosen with a seeded random draw over the thread's customer turns.
- The test set takes **one prefix per thread**. Dev may take up to two, and the bootstrap always resamples threads.

**Fields per item:** business labels, none applies, insufficient information, per member and as consensus. No priority in phase 1.

**Sizes**
- **Test:** n = ⌈30 / p_min⌉, where p_min is the lowest prevalence of **agreed** positives among the labels that should enter decisions, capped at 500. Labels below that prevalence are reported descriptively only.
- **Dev:** about 300 items, including the S2a sample. Panel labels are cheap, so dev is enlarged when S3 shows that intervals are too wide.

**Budget.** Tokens and cost per member are recorded in the dataset manifest. Labeling about 1,000 items with two members costs a few dollars.

## 4. Teacher labeling

| Aspect | Rule |
|---|---|
| Input | Twitter **train-pool** prefixes (in-domain companies, plus some out-of-domain for negatives) for training data; **simulation-pool** prefixes only as labels for simulated agents (E8, E9); dev prefixes only for validation against the reference panel. All built with the same prefix rule |
| Teacher | a strong hosted LLM, prompted with the annotation guide; it is not a member of the reference panel (§3); a local 7–8B model is a cheaper candidate, optionally compared in S2b |
| Output | business labels, none applies, insufficient information; stored in `data/labeled/twitter_teacher/v<N>/` |
| Validation | per label against the reference labels of dev (agreed labels only): precision ≥ 0.85 and recall ≥ 0.6 (point estimates, intervals reported); labels that fail are not taken from the teacher. S2a applies the same thresholds micro-averaged, as a go/no-go; S2b applies them per label, re-checked on the full dev set before C2 |
| Size | about 2,000 in S2a; 2,000–4,000 in C2; the D3 learning curve decides whether to extend (rule below) |
| Provenance | teacher model ID, prompt hash, guide version, date, token usage and cost in the manifest |
| Restrictions | never on dev text for training, never on test text, never on production data; simulation-pool labels reach training only through the feedback loop (Path A). Only the reference-labeling job (§3) may call an LLM on dev or test text |

**Volume rule (fixed before D3).** On dev, compare the encoder's micro-AUPRC at 2,000 and 4,000 teacher labels (averaged over the subset seeds) with a paired thread-level bootstrap. If the 95% interval of the difference includes 0, teacher labeling stops at 4,000. If its lower bound is > 0 and the point estimate is ≥ 0.02, labeling extends to 8,000 if the budget allows. The decision goes into the decisions log.

## 5. Splits and pools

Pools are defined in `configs/pools.yaml` **before** any sampling, including the S2a sample. The rules are exact, so the pandas computation in S2a and the Spark job (B2) produce the same assignment.

- **Thread, company, start.** A thread is the reply tree under an inbound (customer) tweet that has no `in_response_to_tweet_id`. `thread_id` is that root tweet's ID, `started_at` is its `created_at`, and `company` is the author of the first outbound tweet in the thread. Threads without an outbound tweet are dropped.
- **Hash.** `bucket = int(sha256(f"{hash_salt}:{thread_id}").hexdigest()[:8], 16) / 16**8`, a number in [0, 1).
- **Assignment, in this order:**
  1. `company` in `test_only_companies` → test;
  2. `started_at` ≥ `later_period_start` → dev if `bucket` < 0.5, otherwise test;
  3. otherwise by `fractions`, as consecutive intervals of `bucket` in the order train, simulation, dev, test.
- **Test-only companies.** Two companies, drawn once with a recorded seed before any text is read, from the in-domain candidates in §1, excluding:
  - companies with more than 10% of the candidates' outbound tweets (AmazonHelp, Tesco). Holding them out would remove too much training and dev data, and S7 needs AmazonHelp;
  - companies whose domain fit is uncertain (UPSHelp: delivery only; AskPayPal: payments). Test-only companies cannot be inspected before a milestone, so S2a cannot check their fit.

  With two companies, the held-out slice is reported as "on these two companies", not as generalization to unseen companies: the thread bootstrap does not capture variation between companies.
- **Later period.** `later_period_start` is the 85th percentile of `started_at` over in-domain threads (candidate list at freeze time), computed from timestamps only and written into the file as a date. The data spans only a few weeks, so this is a "later period", not a long-term time split.
- **Freeze.** `pools.yaml` v1 is frozen when the first S2a sample is drawn. After that, changing `hash_salt`, `test_only_companies`, `later_period_start` or `fractions` requires a new version, a leakage audit of every labeled item and a decisions-log entry; labeled items keep the pool they were labeled in. Changing `in_domain_companies` is allowed (S2a, S2b), because it moves no thread between pools.

| Source | Unit | Rule |
|---|---|---|
| Bitext | message, after duplicate clustering | **leader clustering** with a strict similarity threshold and no transitive merging, so a whole intent cannot chain into one giant cluster; the manifest reports the largest cluster size. Stratified by intent 80/10/10 on cluster IDs. Plus `unseen_test`: 3 intents held out entirely (`check_cancellation_fee`, `newsletter_subscription`, `switch_account`) |
| Twitter | thread | hash-based pool assignment; held-out companies only in test; threads started after the time cut go only to dev or test; labeled prefixes inherit their thread's pool |
| Production | conversation | by time; the newest window is evaluation |

**Leakage checks**
- **Thread level:** every split is validated by thread ID and by near-duplicate cluster, using MinHash over customer turns in Spark.
- **Embeddings:** compare candidate training data, including teacher-labeled data, against dev and the sealed index of selected test prefixes. Generate test embeddings in the restricted build path before dataset freeze using a fixed audit encoder, not a candidate model. A full embedding pass over 2.8M tweets is not worth its cost.
- A violation fails the pipeline.

### Access, construction and freeze (B0)

The guard is implemented in B0, before S2a sampling, B2/B3 dataset construction or C1 test reference labeling. D1 consumes it; D1 does not introduce a later access exception. Freezing `pools.yaml` fixes membership rules, while freezing a dataset seals its constructed artifacts; these are distinct events.

| Mode | Allowed access | Output and restrictions |
|---|---|---|
| Build/label, before dataset freeze | assigned public source records, deterministic pool assignment, reference-panel labeling of selected test items (the only LLM calls ever made on test text) | protected test artifacts and label-free duplicate indexes; no teacher calls on test, model fitting, scoring or development inspection of test text/labels |
| Leakage audit | candidate-side data and sealed protected indexes only | excluded candidate IDs, reason codes, aggregate counts and index/config hashes; no test examples, labels, vectors, matched test IDs or per-pair similarities leave the auditor |
| Milestone report | frozen test artifacts, only with `--milestone <name>` | one batch for the predeclared models per milestone; record the read in roadmap's test-read ledger before opening data; failures retain the entry |

Build/freeze records include source hashes, pool rules, annotation scope, panel model IDs and prompt hash, index checksums and code/config versions. Define the duplicate algorithm, encoder revision, thresholds and conflict policy in `configs/leakage.yaml` before processing test text. Freeze the resulting index alongside the test dataset. B1/B2 generate thread/MinHash protection and B3 the Bitext exact/MinHash protection; C1 generates the selected-prefix embedding index and the Bitext test embedding index, once the audit encoder is fixed. Before full clustering exists, S2a must run the configured thread/duplicate checks on its proposed sample through the restricted build/audit path; a collision fails the run rather than being waived for the spike.

Protected artifacts are physically partitioned and accessed through a common guard keyed by dataset identity and manifest, not only directory names. A raw-source reread or alternate export cannot bypass an already-frozen test boundary. Audit callers cannot open frozen files, request arbitrary text search, or rebuild a missing index from raw copies. Missing/stale indexes fail closed; an index change needs an explicit dataset-governance decision, never an automatic model-development fallback. A reproducible index may be restored from its checksummed backup.

On a duplicate conflict, exclude the non-test candidate according to the fixed policy; do not move a labeled thread to another pool or alter frozen test membership. Conflicts among non-test pools also fail the job until exclusions produce a disjoint candidate manifest. Log build, freeze and audit operations in an append-only access ledger under `data/audit/`, with summarized decisions in roadmap; these operations produce no test metrics. The milestone test-read ledger remains exclusively for actual frozen-test reads. Test text/indexes are never training features or retrieval sources.

## 6. Production data (observed vs. inferred)

Tables are defined in [interfaces.md](interfaces.md) §4:
- `labeled_conversation`: **observed** final state and decision-time prefixes;
- `suggestion_outcome`: **inferred** outcomes with confidence;
- `prediction_log`: what the model returned.

**Training targets are scoped to evidence.** Each feature row refers to one decision prefix and carries `targets`, `target_mask`, per-label evidence/weights and annotation scope (interfaces.md §3). Known positives/negatives participate in loss; unknown labels are masked from loss, metrics and negative counts. A row with no eligible targets is omitted. `none applies`/out-of-scope requires a complete all-negative assessment; partial annotation cannot establish it.

- An observed label addition may supply a weak positive only for an exactly reconstructed decision prefix under the configured eligibility policy. Record it as `observed_weak`, not as a reference label. Missing labels and removals are not negative assessments under the "ever raised" semantics.
- Reference or validated-teacher assessments can supply positive and negative targets only for the labels and prefix they actually assessed. Labels failing teacher validation remain unknown unless separate eligible evidence exists. Bitext uses its explicit versioned mapping assumptions.
- Path B attribution (`accepted_inferred`, etc.) may restrict eligibility or change weights; it cannot manufacture targets or establish annotation completeness. Inferred acceptance alone is never a ground-truth label.
- A later final label is never projected onto earlier prefixes. Unknown event time, missing messages or conflicting ordering makes reconstruction uncertain and excludes it from training until reconciled.
- Training exports select the current eligible conversation revision, deduplicate by source thread/conversation and decision, and record revision IDs. Reopen invalidates current eligibility; late events or subsequent resolution produce superseding snapshots. Earlier training manifests remain immutable and auditable.

Simulated agents (`sim/`) run only on the simulation pool. They take labels from teacher or reference labels of those threads, never from the model's suggestions. Finalized replay conversations may become training data (`source = replay`); this is the only way simulation-pool text enters training, and it never enters dev or test. Simulation results are never reported as evidence of user value, and as evidence of model improvement only under the controlled-shift rule ([architecture.md](architecture.md) principle 11, [spikes.md](spikes.md) S7).

Replay provenance links `source_thread_id`, the exact prefix hash and teacher/reference evidence through the driver and Path A. A complete simulation annotation is usable only at that same prefix; it does not make earlier messages fully labeled. Replay evaluation reports precision/recall only where independent annotation is complete, with coverage counts; partial ordinary feedback supports observed-action agreement only. Exclude every thread used to train a model from that model's replay evaluation, including alternate revisions and prefixes.

## 7. Storage zones

| Zone | Path | Versioning |
|---|---|---|
| raw | `data/raw/<source>/` | immutable; SHA-256 in manifests |
| curated | `data/curated/<dataset>/v<N>/` | `_manifest.json` (inputs and hashes, code git SHA, config hash, row counts per pool, largest cluster, leakage-check result) |
| labeled | `data/labeled/<set>/v<N>/` | reference sets with panel model IDs, prompt hash, guide version and per-member responses; teacher sets with teacher provenance |
| features | `data/features/<task>/v<N>/` | tied to curated and labeled versions |
| feedback | `data/feedback/<date>/` | append-only export of production tables |
| audit | `data/audit/` | append-only build/freeze/access records, restricted sealed duplicate indexes, exclusion manifests; no committed data |

MinIO replaces local paths only when more than one host needs the data.
