# Internal interfaces

Typed versions live in `src/ticketpilot/contracts/` (pydantic). Change this document, the model and the contract tests in the same commit. Chatwoot-facing contracts are in [chatwoot-integration.md](chatwoot-integration.md). Their test fixtures are **redacted** copies of Spike 1 recordings in `tests/fixtures/chatwoot/`, pinned by SHA-256 in `tests/fixtures/chatwoot/MANIFEST`.

The S1 decision API contract is implemented in `contracts/systemone.py` (A2): request models forbid unrecorded fields, with an optional label `description` as the one allowed unrecorded shape (S1b T13), and the contract tests also validate the JSON examples in chatwoot-integration.md. The fixtures are regenerated only by `scripts/redact_spike1_fixtures.py` from the hash-checked local Spike 1 log.

The B0 access-guard contracts are implemented in `contracts/access.py` and `eval/access.py` (B0): `DataAccessConfig`, `DatasetIdentity`, `FreezeRecord`, `LeakageIndexManifest`, `AccessEvent`, `LeakageAuditResult` (see "Access guard (B0)" in §2).

The B1 shared-ETL contracts are implemented in `contracts/datasets.py` and used by `etl/common.py` (B1): `DatasetManifest`, `LeakageCheckResult`, `SealedIndexProvenance` and the sealed-index member and fingerprint formats (see "Shared ETL (B1)" in §3).

The B3 Bitext job is `etl/bitext.py`, configured by `configs/bitext.yaml` and `configs/leakage.yaml` (`BitextConfig`, `LeakageConfig` in `contracts/configs.py`; see "Bitext ETL (B3)" in §3).

The repository is otherwise at the design/spike stage: DOC1 specifies the contracts below for implementation in C3, D1/D4 and E1/E4/E5/G1; their pydantic models and tests are not yet implemented. Once implemented, schema changes require synchronized contract tests and models.

## 1. Text and model output

`text.normalize_transcript(messages) -> NormalizedTranscript`

| Field | Type | Notes |
|---|---|---|
| `turns` | list of `{role, text}` | at most 20, chronological (Chatwoot's rule) |
| `text` | str | `"customer: ...\nagent: ...\n"`; whitespace collapsed; PII masked (`[EMAIL]`, `[PHONE]`, `[URL]`, `[HANDLE]`, `[NUMBER]`); Bitext `{{...}}` placeholders mapped to the same masks or `[ENTITY]` |
| `raw_hash` | str | SHA-256 of the **unmasked** turns (masking would merge different texts) |
| `conversation_key` | str | SHA-256 of the first **three** messages in the window. A single opening message ("hi") would collide across conversations. Stable only while the conversation has ≤ 20 public messages |

Implemented in A3 (`text/`, `contracts/text.py`; bump `PREPROCESSING_VERSION` whenever the output for the same input changes). Version 2 (B3) maps every other Bitext placeholder to `[ENTITY]`:
- **Window:** the latest 20 messages. Chatwoot's ~60,000-character cap is not reproduced.
- **Masks**, in order:
  1. Bitext placeholders, matched by name: e-mail → `[EMAIL]`; URL/website → `[URL]`; phone/hotline/helpline/toll-free/contact number → `[PHONE]`; number/amount/ID → `[NUMBER]`; every other placeholder (e.g. `{{Person Name}}`, `{{Account Type}}`) → `[ENTITY]`, so no Bitext-only token remains.
  2. URLs (`http(s)://`, `www.`; trailing punctuation kept).
  3. E-mails.
  4. Handles (`@name`, `@123`).
  5. Phone numbers: 9–15 digits, with a leading `+` or a separator.
  6. Standalone numbers, including decimals and versions.

  Names and HTML entities (`&amp;` in the Twitter data) are not changed.
- **Hashes:** SHA-256 over the canonical JSON `[[role, text], ...]` of the **exact** unmasked messages (no whitespace collapse), so roles and turn boundaries are unambiguous. S1b T9 decides whether S4 rebuilds this exactly.

`text.input_view(transcript, view, max_length, count_tokens=count_words) -> str`. v1 implements `full_truncated`:
- It keeps the most recent whole turns whose rendered `role: text` lines fit `max_length`.
- If the newest turn alone does not fit, it keeps that turn's first words.
- The length unit is whitespace words by default; encoders pass their tokenizer's counter.

`latest_turn` follows in phase 2. The view is part of the model config.

`M1Output` (consumed by `tp-api` and later by M2):

| Field | Notes |
|---|---|
| `model_name`, `model_version` | |
| `bundle_id` | immutable manifest digest; identifies the entire inference pipeline |
| `label_probs` | map business label → calibrated probability (mapped labels only) |
| `returned_scores` | map business label → score returned to Chatwoot (operating point at 0.5; 0 for unmapped or disabled labels) |
| `unmapped_labels` | labels in the request that the model does not know |

`DisplayPolicyInput`: ordered candidate question keys and labels, returned scores, `display_policy_version`. `DisplayPolicyOutput`: ordered `expected_shown_keys` (at most 3). The shared policy follows architecture.md §7; expected display is not observed UI exposure. The verified tie rule is versioned with the policy.

`InferenceBundleManifest`: `schema_version`, `bundle_id` (digest of canonical manifest content excluding this field), `model_name`, `model_version`, `files` (relative path → SHA-256), `runtime_compatibility`, `preprocessing_version`, ordered `label_ids`, `mapping_hash`, `input_view`, `max_length`, `display_policy_version`, `training_manifest_hashes`, `dev_manifest_hash`, `evaluation_run_id`. Files include model/baseline artifacts, tokenizer/vocabulary, calibrator, thresholds, disabled labels, score transform, priority rules and response-affecting config. Baseline bundles explicitly mark inapplicable components; they do not silently omit required files. E1 validates the manifest and loads one complete bundle atomically.

`DecisionPolicyEvaluation`: `recipe_hash`, `dev_manifest_hash`, `fold_manifest_hash`, per-item `outer_fold`, `policy_hash`, `raw_scores`, `calibrated_probs`, `returned_scores`, ordered candidates and expected shown keys. A distinct `release_policy_hash` identifies the all-dev refit; release-fit scores cannot replace fold-isolated evaluation scores.

## 2. Configuration

### `configs/pools.yaml`
```yaml
version: 1                         # frozen when the first S2a sample is drawn (data.md §5)
hash_salt: tp-pools-v1             # never changed after freezing
# bucket = int(sha256(f"{hash_salt}:{thread_id}").hexdigest()[:8], 16) / 16**8, with thread_id = root tweet ID
# order: company in test_only_companies → test; later period → dev (bucket < 0.5) or test; else by fractions
in_domain_companies: [AmazonHelp, Tesco, sainsburys, AskTarget, ...]   # refined in S2a, frozen in S2b; changing it moves no thread
test_only_companies: [...]         # result of test_only_draw
test_only_draw:
  seed: <int>                      # recorded before the draw
  n: 2
  excluded: [AmazonHelp, Tesco, UPSHelp, AskPayPal]   # > 10% of candidate volume; uncertain domain fit
later_period_start: <date>         # 85th percentile of in-domain thread start times, from timestamps only
later_period_split: { dev: 0.5, test: 0.5 }
fractions: { train: 0.70, simulation: 0.10, dev: 0.10, test: 0.10 }   # earlier threads; consecutive bucket intervals in this order
```

### `configs/taxonomy.yaml`
```yaml
version: 1
intents:
  - id: get_refund
    description: Customer asks for money back for an order or charge
  - id: payment_issue
    description: A payment failed, was declined or charged incorrectly
  # ...
```

### `configs/label_mapping.yaml`
```yaml
version: 1
account_labels:
  billing:
    intents: [payment_issue, check_invoice, get_invoice]
    description: null            # name-only, like most real accounts
  refund:
    intents: [get_refund, track_refund, check_refund_policy]
    description: null
```

The repository holds a provisional **v0** (A4): the five starting candidates of data.md §2, name-only, with no intents yet. S2a revises it, B4 adds intents, and S2b freezes it. Label names are matched exactly, so a label Chatwoot sends that is not a key here is unmapped.

### `configs/priority_rules.yaml`
```yaml
version: 1
default: medium                  # used when no rule matches, and on internal error
confidence: 0.5                  # required on the wire; ignored by Chatwoot's UI
rules:                           # in order; the first rule with a matching phrase wins
  - choice: urgent
    phrases: [outage, "is down", hacked, fraud, ...]
  - choice: high
    phrases: ["charged twice", refund, "never arrived", ...]
  - choice: low
    phrases: [feedback, thanks, ...]
```
- Phrases match whole words, case-insensitively, in the customer's turns of the normalized transcript.
- A choice that the request does not offer falls back to `default`. If `default` is not offered either, the first offered option is used.
- The rubric is written in the file's header.

### `tp-api` keyword baseline (A4)

Until E1 loads inference bundles, `tp-api` answers label questions with the phase-0 `keyword` family and reports `model: ticketpilot-m1@keyword`.
- **Matching:** a mapped label scores the number of whole-word, case-insensitive matches of its name in the customer's turns (`raw_score`). `_`, `-` and spaces in a name are equivalent, and a plural `s`/`es` is accepted.
- **Returned score:** `hits / (hits + 1)`, so one hit reaches Chatwoot's 0.5 cutoff. It is a ranking score, not a calibrated probability.
- **Environment:**
  - `TP_API_TOKEN` (required): the S1 bearer token.
  - `TP_LABEL_MAPPING` and `TP_PRIORITY_RULES`: override the repository configs.
- **Metrics:** `tp_api_requests_total{outcome}`, `tp_api_contract_errors_total`, `tp_api_condition_rejected_total`, `tp_api_internal_errors_total`, `tp_api_unmapped_labels_total{label}`, `tp_api_zero_suggestion_requests_total`, `tp_api_stage_seconds{stage}`.
- **Not in A4:** prediction logging (E3).

### `configs/teacher.yaml`
```yaml
model: <hosted LLM id>
guide_version: 0
prompt_file: configs/prompts/teacher_v0.txt
pools: [train, simulation]         # train → training data; simulation → simulated-agent labels only
validation_pool: dev               # validation runs only; output goes to eval reports, never to labeled/twitter_teacher
max_items: 4000
acceptance: { min_precision: 0.85, min_recall: 0.60 }   # per label, on dev, against agreed reference labels
```

### `configs/reference.yaml` (DOC2)
```yaml
models:                            # exactly two, from two different providers; neither may equal teacher.yaml's model
  - { id: <hosted LLM id>, provider: <name> }
  - { id: <hosted LLM id>, provider: <name> }
guide_version: 0
prompt_file: configs/prompts/reference_v0.txt   # separate from the teacher prompt
temperature: 0
sets: [dev, test, priority]        # test only in B0 build mode, before freeze
consensus: unanimous               # per label: agree → label; disagree → masked (unknown)
insufficient_info: any             # either member says insufficient → excluded from precision
```
The job refuses to run if a panel model equals the teacher's model or both members share a provider.

### `configs/m1_triage.yaml`
```yaml
experiment: m1-triage
data:
  train: data/features/m1_multilabel/v1
  dev: data/labeled/twitter_dev/v1
model:
  family: encoder_multilabel     # keyword | tfidf_lr | zero_shot | encoder_multilabel | llm_reference
  base: <pretrained encoder id>
  input_view: full_truncated
  max_length: 256
  label_text: name_only          # used by zero_shot and llm_reference
train: { epochs: 3, lr: 2.0e-5, batch_size: 32, seed: 13 }
learning_curve:                  # D3; teacher labels only; volume rule in data.md §4
  sizes: [500, 1000, 2000, 4000] # nested subsets, sampled by thread
  seeds: [13, 14, 15]
  early_stopping: { holdout: 0.1, max_epochs: 10 }   # split of each subset, never dev
calibration: { method: platt, per_label_intercept: true }
evaluation:
  outer_folds: 5
  inner_folds: 4
  fold_seed: 13
  group_by: thread_and_duplicate_cluster
  offline_candidates: all_declared_labels  # no prior assignments assumed
decision:
  target_shown_precision: 0.8    # on the lower 95% bound; mapped to 0.5
  min_fit_positives: 30          # fitting folds only; insufficient support disables label
  policy_file: configs/decision_policy.yaml
gate:                            # non-inferiority, fixed before data
  delta_precision: 0.05
  delta_coverage: 0.05
  bootstrap: { unit: thread, n: 2000 }
```

### Additional versioned configs

| File | Required choices |
|---|---|
| `configs/decision_policy.yaml` | returned-score transform, threshold grid and deterministic search order/objective, interval method and resamples, minimum shown support, disabled-label behavior, display cutoff 0.5, top-k 3, tie rule verified by S1b T15; search evaluates complete threshold vectors under the display policy |
| `configs/data_access.yaml` | protected roots and dataset identities, build/freeze/report permissions, permitted milestone names, report ledger and build/audit ledger paths, sealed-index roots; audit mode has no frozen-file read permission |
| `configs/leakage.yaml` | normalizer/hash/MinHash settings, fixed audit encoder revision, embedding similarity threshold, cluster conflict policy; fixed before processing test text, never selected using test matches. v1 (B3): `preprocessing_version`, `exact` (`exact_sha256`), `bitext_near_duplicate` (`leader_jaccard`, threshold 0.8 on `text.word_set`, order salt), `minhash` (`minhash_lsh`, 128 permutations in 16 bands, seed), `conflict_policy: exclude_non_protected`; the embedding settings are added by C1 |
| `configs/bitext.yaml` | Bitext source path, split salt, fractions (train 0.8, dev 0.1, test 0.1), the three unseen intents; fixed before the build reads text |
| `configs/serving.yaml` | desired bundle reference, cache TTL/capacity, warm-up/compatibility checks, activation timeout, spool bounds; response-affecting choices are copied into the bundle |
| `configs/feedback.yaml` | inactivity delay, reconciliation delay, worker lease, retry/backoff limits, requeue policy, timestamp uncertainty rules, per-evidence eligibility/weights and retention; no missing-label-as-negative option |
| `configs/routing.yaml` | default `mode: suggest_only`, confidence cutoff, label-to-team mapping; `conditional_assign` requires G1 capability evidence and precondition contract |

### Access guard (B0)

`configs/data_access.yaml` lists the protected datasets (`<name>@<version>`, files in `<root>/v<version>/`), raw sources, the sealed-index root, the two append-only JSONL records under `data/audit/` (access ledger, freeze registry), the test-read ledger (`docs/roadmap.md`) and the permitted milestones. `AccessGuard` in `eval/access.py` enforces it:

| Mode | API | Allowed | Refused |
|---|---|---|---|
| development | `open_development(path)` | unprotected files | paths under any protected root (after resolving symlinks and `..`), byte-identical copies of frozen files |
| build | `build(identity, reason)` → `read_raw`, `write`, `release`, `freeze` | raw sources; writes inside its own version directory; releases of non-test outputs whose member IDs are not frozen | unknown or already-frozen identities; non-raw inputs; writes after freeze |
| audit | `audit(reason)` → `check(candidates)` | candidate IDs and fingerprints against all sealed indexes | any file access; missing or changed indexes fail closed (`StaleArtifactError`) |
| report | `report(milestone, identity, models)` → `open(name)` | files of one frozen dataset, each re-hashed against its freeze record | unknown milestones, undeclared models, unfrozen datasets, a second successful read per milestone and dataset, missing ledger table |

`freeze` writes `_manifest.json` (provenance, file hashes, index manifest), the sealed index (member ID → duplicate fingerprints, no labels or text), a `FreezeRecord` line, and makes the files read-only. A report appends `| date | milestone | identity (sha256:<manifest prefix>) | models | started (read <id>) |` to the roadmap table before opening anything, then sets the status to `ok` or `failed: <error>`; rows are never removed. Every operation, including denials, appends an `AccessEvent` without content.

Numeric operational defaults are fixed by their implementation tasks and tests; unverified external behavior is not assigned a guessed default. Deployment cannot enable an incomplete policy.

## 3. Datasets (Parquet, one directory per version, with `_manifest.json`)

### `curated/bitext/v{N}`
`id`, `text`, `intent`, `category`, `flags`, `response`, `dup_cluster`, `split` ∈ {train, dev, test, unseen_test}

This directory holds `train.parquet` and `dev.parquet`; the test and unseen-test rows (same columns) are the protected datasets `bitext_test@N` (`test.parquet`) and `bitext_unseen_test@N` (`unseen_test.parquet`). The manifest's `row_counts` cover all four splits.

### `curated/twitter/v{N}/threads`
`thread_id` (root tweet ID), `company` (author of the first outbound tweet), `in_domain`, `turns` (array of {role, text, created_at}, masked), `n_turns`, `started_at`, `ended_at`, `dup_clusters`, `pool` ∈ {train, simulation, dev, test}

Test partitions are physically separated from ordinary train/dev readers. B0 protects dataset identity as well as paths, including alternate exports and raw-source routes (data.md §5).

### Sealed leakage index (restricted, label-free)

`LeakageIndexManifest`: dataset/build ID, protected membership digest, data/config/code hashes, normalizer and fixed encoder revision, index checksums, freeze time. Internal entries contain protected item/thread identifiers, duplicate fingerprints and, for selected evaluation prefixes, audit embeddings. They contain no labels and are not exported to training or evaluation callers. `LeakageAuditResult` exposes only candidate-side exclusion IDs, reason codes, aggregate counts and index/config hashes; no matched test IDs, text, labels, vectors or per-pair similarities. Missing/mismatched indexes fail closed; the auditor cannot reconstruct them from frozen files or raw copies.

### Shared ETL (B1)

`etl/common.py` holds what every ETL job shares. The rules are implemented once, in Python; `check_leakage_frame` only streams a Spark DataFrame's columns into the same checker.

- **Spark session:** `spark_session()` is local only (`local`, `local[N]`, `local[*]`), in UTC, bound to `127.0.0.1`, UI off by default. PySpark 3.5 needs a Java 17 runtime.
- **Leakage check** (`check_leakage(rows, protected_pools)`). Input rows carry `item_id`, `thread_id`, `pool` and near-duplicate `clusters`; a Bitext message is its own thread.
  1. Every non-protected thread with an item in a cluster that also holds a protected item is excluded, with all its items (reason `duplicate_cluster`). Protected membership never changes.
  2. A thread in more than one pool, or a cluster that still spans more than one pool after step 1, is a conflict. Conflicts raise `LeakageViolation` and fail the job; no exclusion rule exists for them.
  3. Results and errors carry counts and excluded candidate IDs only, never protected IDs.
- **`LeakageCheckResult`:** `protected_pools`, `items_checked`, `threads_checked`, `clusters_checked`, `largest_cluster_items`, `thread_conflicts`, `cluster_conflicts`, `excluded` (list of `CandidateExclusion`). `passed` means both conflict counts are 0.
- **`DatasetManifest`** (`_manifest.json` of an ordinary dataset version, data.md §7; written once by `write_manifest`):

  | Field | Notes |
  |---|---|
  | `dataset`, `version` | `<zone>/<name>` with zone ∈ curated, labeled, features, and an integer version; the directory must end in `<dataset>/v<version>` |
  | `created_at`, `code_version` | git SHA, with `-dirty` if the worktree had changes |
  | `inputs`, `configs` | relative path → SHA-256; at least one each |
  | `files` | every output file (relative path → SHA-256), excluding the manifest; symlinks are refused |
  | `row_counts` | per pool or split, after exclusions; must sum to `items_checked − len(excluded)` |
  | `extra_counts` | optional breakdowns, e.g. `{"company": {...}}` |
  | `leakage_check` | a passed `LeakageCheckResult`; a failed check gets no manifest |
  | `provenance` | optional string entries |

  Protected datasets get their manifest from the B0 guard's `freeze`.
- **Sealed fingerprint index** (`seal_fingerprint_index(guard, session, members, provenance)`): freezes the build session's dataset through B0, then re-verifies the index checksum and membership digest by an audit.
  - Members are thread or item IDs (`^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$`).
  - Fingerprints are method-prefixed lowercase hex digests (`<method>:<16–64 hex>`, e.g. `minhash_lsh.b03:0123456789abcdef`), so no text, label or vector can enter the index. Invalid entries are refused without echoing them.
  - `SealedIndexProvenance`: `fingerprint_method`, `preprocessing_version` (must equal the running `PREPROCESSING_VERSION`), `sources` and `configs` (relative path → SHA-256, at least one each). It is stored as flat string entries in the frozen manifest's `provenance` (`fingerprint_method`, `preprocessing_version`, `source:<path>`, `config:<path>`); other provenance keys may be added but cannot reuse these.

### Bitext ETL (B3)

`etl/bitext.py` (`python -m ticketpilot.etl.bitext --dataset-version N`) builds `curated/bitext/vN` and freezes `bitext_test@N` and `bitext_unseen_test@N`. It is plain Python, not Spark: the B0 guard reads and writes bytes, and the source has about 27,000 rows.

- **Input:** the raw CSV, read only through a build session and parsed as CSV. Item IDs are `bitext:<row number>` (5 digits).
- **Normalization:** `text` (the instruction) and `response` get the shared masks and whitespace collapse; `intent`, `category` and `flags` are trimmed and otherwise kept as in the source (no category mapping).
- **Clusters:** leader clustering on `text.word_set` (lowercase words and mask tokens). Leaders are visited in SHA-256(`order_salt`:id) order; an item joins the first earlier leader with Jaccard ≥ the threshold, otherwise it becomes a leader. No transitive merging; identical texts share a cluster. `dup_cluster` is the leader's ID.
- **Split:** items of the unseen intents go to `unseen_test`. Every other cluster goes whole to train, dev or test, stratified by its leader's intent: clusters ordered by SHA-256(`split_salt`:cluster), cut where the cumulative item count reaches 80% and 90%. A seen item in a cluster that holds a held-out item is put in train and then excluded by the B1 leakage check (`duplicate_cluster`).
- **Sealed indexes:** members are the item IDs of each protected dataset; fingerprints are `exact_sha256:<sha256 of text>` plus 16 `minhash_lsh.bNN:<hex>` bands of the word set (`fingerprint_method` `exact_sha256-minhash_lsh`). A band match approximates the threshold and errs towards excluding more candidates. Embedding indexes for Bitext are built by C1, with the fixed audit encoder.
- **Refusals:** a preprocessing version other than `configs/leakage.yaml`'s, an existing or frozen version, unseen intents missing from the data, a changed source between the two sessions, and any leakage conflict fail the job before or instead of writing.

### `labeled/twitter_{dev|test}/v{N}` (reference panel)
| Column | Notes |
|---|---|
| `item_id` | `<thread_id>:<prefix_len>` |
| `thread_id`, `company`, `in_domain` | bootstrap unit and slices |
| `prefix_text` | transcript at the decision point (ends with a customer turn) |
| `labels` | business labels both panel members assign (may be empty) |
| `none_applies` | bool |
| `insufficient_info` | bool; true if either member says so |
| `panel_models`, `panel_responses` | provenance: both model IDs and each member's raw labels |
| `prompt_hash`, `guide_version` | |
| `assessed_labels`, `annotation_scope` | labels on which the members agree for this exact prefix; scope ∈ complete, partial; complete requires agreement on all declared labels |

### `labeled/twitter_teacher/v{N}`
Same label columns as the reference sets (without `panel_*`), plus `pool` ∈ {train, simulation}, `teacher_model`, `prompt_hash`, `guide_version`, `raw_response`. Simulation rows are used only as simulated-agent labels (E8).

### `features/m1_multilabel/v{N}`
`item_id`, `thread_id`, `prefix_hash`, `text`, `targets` (map business label → 0/1), `target_mask` (same keys → bool), `target_evidence` (per-label kind, source record, guide/mapping version and decision cutoff), `annotation_scope` ∈ {complete, partial}, `source` ∈ {bitext, teacher, replay, production}, `feedback_revision_id` (required for replay/production), `is_out_of_scope` (bool or null), `weight` (per-label), `pool`.

`target_mask[label] = false` means unknown: its stored target is a serialization placeholder, ignored by loss, label metrics and negative counts. Evidence kinds are `mapped`, `reference`, `teacher`, `observed_weak`; inferred suggestion outcomes are not evidence kinds. Complete scope requires all labels known; `is_out_of_scope = true` requires complete scope and all-negative targets, and is null for partial scope. Drop rows with no eligible targets. Bitext targets follow the versioned mapping; an intent that maps to a label is never a negative for it. Failed teacher-validation labels are masked unless separate eligible evidence exists. Replay means finalized simulation-pool conversations from Path A; evidence must refer to the exact replayed prefix, never a later teacher-labeled prefix.

## 4. Operational tables (Postgres `tp`)

### `prediction_log` (one row per S1 question)
| Column | Notes |
|---|---|
| `id`, `created_at`, `request_id` | |
| `raw_hash`, `conversation_key` | match keys |
| `question_key`, `question_kind` | kind ∈ {label, priority, condition_rejected} |
| `question_position`, `questions_hash` | ordered request identity; hash covers keys, kinds, instructions and criteria |
| `label_name`, `label_description` | nullable |
| `label_mapped` | bool; false → returned 0 |
| `raw_score`, `calibrated_prob`, `returned_score` | label questions |
| `choice`, `confidence` | priority |
| `model_name`, `model_version`, `input_view` | |
| `bundle_id`, `display_policy_version` | active complete bundle and shared display policy |
| `expected_shown_rank` | nullable; 1–3 after candidate filtering/top-k, not a browser exposure event |
| `latency_ms`, `stage_latencies` (jsonb) | |
| `is_repeat` | same account, raw hash, bundle and ordered questions within the cache TTL |
| `error` | nullable; set when the fail-safe answer was returned |

The zero-suggestion rate is computed per `request_id` (no label question with `returned_score` ≥ 0.5).

### `webhook_event`
`id`, `received_at`, `delivery_id` (unique), `event`, `account_id`, `conversation_id`, `event_at` (nullable, from verified event semantics), `ordering_status` ∈ {known, uncertain}, `signature_ok`, `meaningful` (passes the diff filter), `raw_body` (bytes, for signature checks), `payload` (jsonb), `processed_at`. Message timestamps cannot automatically serve as label-change timestamps. Receipt and required work-item creation commit before success is acknowledged.

### `work_item`
`id`, `kind`, `event_id` (nullable for scheduled reconciliation), `account_id`, `conversation_id`, `idempotency_key` (unique), `state` ∈ {pending, leased, succeeded, failed}, `attempts`, `available_at`, `lease_token`, `lease_expires_at`, `last_error`, `completed_at`. Expired leases may be reclaimed; completion checks the current token. Derived writes and successful completion commit together. Bounded retry exhaustion retains failed work for explicit, audited requeue. A scheduled finalization must recheck current conversation state.

### `conversation_state`
`account_id`, `conversation_id` (composite unique key), `revision`, `current_feedback_revision_id` (nullable), `status`, `training_eligible`, `reconcile_after`, `last_reconciled_at`. Serialize updates per conversation and compare revisions when committing S4-derived results. Reopen or unresolved ordering invalidates eligibility without mutating historical feedback snapshots.

### `labeled_conversation` (observed)
`id`, `account_id`, `conversation_id`, `revision` (unique with account/conversation), `supersedes_id`, `finalized_at`, `finalization_reason`, `source_event_ids`, `final_labels`, `final_priority`, `team_id`, `transcript` (normalized), `decisions` (list of `FeedbackDecision`), `label_source` (jsonb: label → {source ∈ accepted_inferred | added_independently | automation | unknown, confidence}), `pool`, `source_thread_id` (required for replay). Snapshots are immutable; current eligibility lives in `conversation_state`.

`FeedbackDecision`: `decision_id`, `label`, `action` ∈ {added, removed, assessed}, `event_at`, `message_cutoff`, `prefix_hash`, `prefix_text`, `reconstruction_status` ∈ {exact, uncertain}, `evidence_kind`, `evidence_ref`, `assessed_targets` (label → 0/1, only explicitly assessed labels), `annotation_scope`, `attribution` (optional inferred source/confidence/outcome reference for this decision). Unknown timestamps/cutoffs are nullable and require uncertain status. A list preserves repeated add/remove decisions; final labels never overwrite their history. The revision-level `label_source` is a summary, not a substitute for decision-level attribution. Only exact, eligible evidence generates training targets. Explicit negative assessment requires reference/validated-teacher evidence; removal alone does not prove a request was never raised.

### `suggestion_outcome` (inferred)
`id`, `prediction_id`, `conversation_id`, `match_type` ∈ {time_window, time_window_hash_checked}, `match_confidence`, `label_name`, `outcome` ∈ {accepted_inferred, added_independently, automation, unknown}, `decided_at`.

Dropped links (several candidate requests in the window) are counted in a `match_stats` table per day: `candidates`, `linked`, `dropped_ambiguous`, `unmatched`.

### `routing_log` (phase 3)
`id`, `created_at`, `account_id`, `conversation_id`, `inputs` (jsonb: `M1Output`), `proposed_team_id`, `mode`, `capability_evidence_ref`, `action_key`, `expected_assignment_state`, `action` ∈ {suggested, assigned, skipped_low_conf, skipped_already_assigned, skipped_conflict, pending_reconciliation}, `outcome_reassigned`, `first_response_s`. Effect metrics are nullable for unexecuted suggestions. The external conditional-write schema is defined only after G1 verifies it; it is not an assumed Chatwoot feature.

### `draft_log` (phase 3)
`id`, `created_at`, `conversation_id` (parsed from the S2 prompt), `retrieved` (jsonb: article ID, passage, updated_at), `draft`, `followups` (jsonb), `model_version`, `next_agent_message`, `edit_distance`, `outcome` ∈ {sent_as_is, edited, replaced, unknown}.

## 5. Naming

| Thing | Convention | Example |
|---|---|---|
| MLflow experiment | `m{n}-{name}` | `m1-triage` |
| Registered model | `tp-m{n}-{task}` | `tp-m1-label` |
| Aliases | `@champion`, `@challenger` | |
| Dataset version | integer | `curated/bitext/v3` |
| Docker image | `ticketpilot/{component}:{git-sha}` | |
| Metrics | `tp_{component}_{metric}` | `tp_api_stage_seconds`, `tp_worker_match_rate` |
