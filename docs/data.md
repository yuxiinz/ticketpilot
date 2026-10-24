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

**Candidate in-domain companies (retail / e-commerce; final list fixed in Spike 2).** Outbound tweet counts in parentheses:
- AmazonHelp (169,840), Tesco (38,573), sainsburys (19,466), AskTarget (13,218)
- ArgosHelpers (12,174), marksandspencer (11,504), AskPayPal (11,298), Morrisons (10,126)
- AskeBay (9,686), AldiUK (8,114), NikeSupport (3,468), Walmart (2,643), NeweggService (1,079)
- UPSHelp (17,817) is a delivery-only candidate.

AmazonHelp alone is larger than all the others combined, so sampling is stratified by company. All other companies form the **out-of-domain** slice.

**What it is good for:** real, informal, multi-turn customer language; teacher-labeled training data; human-labeled evaluation; realistic replay traffic; Spark-scale ETL.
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
  - Spike 2 fixes the final set from measured coverage and prevalence. If coverage is low, labels are added from the most frequent uncovered requests (for example `product_availability` or `store_experience`). Bitext is not needed for them, because teacher labels provide the training signal.
- **Mapping** (`configs/label_mapping.yaml`, versioned): business label ↔ internal intents, many-to-many, with an optional description for each business label.
  - It converts Bitext intents into label targets.
  - It defines labels in the annotation guide.
  - It prevents false negatives during sampling.

## 3. Human annotation

Annotation produces the Twitter **dev** set and the **frozen test** set (and, in phase 2, an independent priority set).

**Guide** (`docs/annotation-guide.md`, v0 written in Spike 2). It covers:
- label semantics ("ever raised in the transcript window");
- multi-label rules;
- **none applies**;
- **insufficient information** (excluded from precision, counted separately).

The priority rubric is added in phase 2.

**Unit and prefix rule**
- The unit is a thread prefix that ends with a customer turn. That is the moment an agent would label.
- Which customer turn ends the prefix is chosen with a seeded random draw over the thread's customer turns.
- The test set takes **one prefix per thread**. Dev may take up to two, and the bootstrap always resamples threads.

**Fields per item:** business labels, none applies, insufficient information. No priority in phase 1, to keep each item under about a minute.

**Blindness:** annotators see no model or teacher output.

**Second annotator**
- A second person (a classmate) labels **60–100** dev items independently. Agreement is reported as Cohen's κ per label and as positive agreement, with bootstrap intervals; disagreements are adjudicated.
- If no second person is available, agreement with the teacher LLM is reported under that name, never as κ, and the README states the limitation.

**Sizes, derived from Spike 2 prevalence (not fixed in advance)**
- **Test:** n = ⌈30 / p_min⌉, where p_min is the lowest prevalence among the labels that should enter decisions, capped at 500. Labels below that prevalence are reported descriptively only.
- **Dev:** about 200–300 items, including the Spike 2 sample, plus a small batch added per retraining cycle.

**Budget estimate.** About 400–800 items at roughly 40–60 s each, i.e. 5–13 hours, spread over phase 1. Spike 2 measures the real throughput.

## 4. Teacher labeling

| Aspect | Rule |
|---|---|
| Input | Twitter **train-pool** prefixes (in-domain companies, plus some out-of-domain for negatives), built with the same prefix rule |
| Teacher | a strong hosted LLM, prompted with the annotation guide; a local 7–8B model is a cheaper candidate compared in Spike 2 |
| Output | business labels, none applies, insufficient information; stored in `data/labeled/twitter_teacher/v<N>/` |
| Validation | per label on the human-labeled dev set: precision ≥ 0.85 and recall ≥ 0.6 (point estimates, intervals reported); labels that fail are not taken from the teacher |
| Size | a few thousand prefixes in phase 1 |
| Provenance | teacher model ID, prompt hash, guide version, date, token usage and cost in the manifest |
| Restrictions | never run on dev text for training, never on test text, never on production data |

## 5. Splits and pools

Pools are defined in `configs/pools.yaml` **before** any sampling:
- a hash of the thread ID decides the pool;
- the in-domain and held-out company lists;
- a time cut ("later period"; the data spans only a few weeks).

| Source | Unit | Rule |
|---|---|---|
| Bitext | message, after duplicate clustering | **leader clustering** with a strict similarity threshold and no transitive merging, so a whole intent cannot chain into one giant cluster; the manifest reports the largest cluster size. Stratified by intent 80/10/10 on cluster IDs. Plus `unseen_test`: 3 intents held out entirely (`check_cancellation_fee`, `newsletter_subscription`, `switch_account`) |
| Twitter | thread | hash-based pool assignment; held-out companies only in test; threads started after the time cut go only to dev or test; annotated prefixes inherit their thread's pool |
| Production | conversation | by time; the newest window is evaluation |

**Leakage checks**
- **Thread level:** every split is validated by thread ID and by near-duplicate cluster, using MinHash over customer turns in Spark.
- **Embeddings:** similarity is checked only between the labeled sets (dev, test) and the training data, including teacher-labeled data. A full embedding pass over 2.8M tweets is not worth its cost.
- A violation fails the pipeline.

## 6. Production data (observed vs. inferred)

Tables are defined in [interfaces.md](interfaces.md) §4:
- `labeled_conversation`: **observed** final state and decision-time prefixes;
- `suggestion_outcome`: **inferred** outcomes with confidence;
- `prediction_log`: what the model returned.

Simulated agents (`sim/`) run only on the simulation pool. They take labels from teacher or human labels, never from the model's suggestions. Their outputs test the pipeline and are never reported as evidence of user value or model improvement.

## 7. Storage zones

| Zone | Path | Versioning |
|---|---|---|
| raw | `data/raw/<source>/` | immutable; SHA-256 in manifests |
| curated | `data/curated/<dataset>/v<N>/` | `_manifest.json` (inputs and hashes, code git SHA, config hash, row counts per pool, largest cluster, leakage-check result) |
| labeled | `data/labeled/<set>/v<N>/` | human sets with annotator IDs and guide version; teacher sets with teacher provenance |
| features | `data/features/<task>/v<N>/` | tied to curated and labeled versions |
| feedback | `data/feedback/<date>/` | append-only export of production tables |

MinIO replaces local paths only when more than one host needs the data.
