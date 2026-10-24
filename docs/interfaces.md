# Internal interfaces

Typed versions live in `src/ticketpilot/contracts/` (pydantic). Change this document, the model and the contract tests in the same commit. Chatwoot-facing contracts are in [chatwoot-integration.md](chatwoot-integration.md). Their test fixtures are **redacted** copies of Spike 1 recordings in `tests/fixtures/chatwoot/`, pinned by SHA-256 in `tests/fixtures/chatwoot/MANIFEST`.

## 1. Text and model output

`text.normalize_transcript(messages) -> NormalizedTranscript`

| Field | Type | Notes |
|---|---|---|
| `turns` | list of `{role, text}` | at most 20, chronological (Chatwoot's rule) |
| `text` | str | `"customer: ...\nagent: ...\n"`; whitespace collapsed; PII masked (`[EMAIL]`, `[PHONE]`, `[URL]`, `[HANDLE]`, `[NUMBER]`); Bitext `{{...}}` placeholders mapped to the same masks |
| `raw_hash` | str | SHA-256 of the **unmasked** turns (masking would merge different texts) |
| `conversation_key` | str | SHA-256 of the first **three** messages in the window. A single opening message ("hi") would collide across conversations. Stable only while the conversation has ≤ 20 public messages |

`text.input_view(transcript, view, max_length) -> str`. v1 implements `full_truncated` (keep the most recent turns that fit). `latest_turn` follows in phase 2. The view is part of the model config.

`M1Output` (consumed by `tp-api` and later by M2):

| Field | Notes |
|---|---|
| `model_name`, `model_version` | |
| `label_probs` | map business label → calibrated probability (mapped labels only) |
| `returned_scores` | map business label → score returned to Chatwoot (operating point at 0.5; 0 for unmapped or disabled labels) |
| `unmapped_labels` | labels in the request that the model does not know |

## 2. Configuration

### `configs/pools.yaml`
```yaml
version: 1
hash_salt: tp-pools-v1             # thread_id hash → pool
in_domain_companies: [AmazonHelp, Tesco, sainsburys, AskTarget, ...]   # fixed in Spike 2
test_only_companies: [...]         # in-domain companies held out entirely
later_period_start: 2017-11-20     # example; threads started on/after it go only to dev or test (by hash)
fractions: { train: 0.70, simulation: 0.10, dev: 0.10, test: 0.10 }   # for earlier threads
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

### `configs/teacher.yaml`
```yaml
model: <hosted LLM id>
guide_version: 0
prompt_file: configs/prompts/teacher_v0.txt
pool: train
max_items: 4000
acceptance: { min_precision: 0.85, min_recall: 0.60 }   # per label, on dev
```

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
calibration: { method: platt, per_label_intercept: true, cross_fit_folds: 5 }
decision:
  target_shown_precision: 0.8    # on the lower 95% bound; mapped to 0.5
gate:                            # non-inferiority, fixed before data
  delta_precision: 0.05
  delta_coverage: 0.05
  bootstrap: { unit: thread, n: 2000 }
```

## 3. Datasets (Parquet, one directory per version, with `_manifest.json`)

### `curated/bitext/v{N}`
`id`, `text`, `intent`, `category`, `flags`, `response`, `dup_cluster`, `split` ∈ {train, dev, test, unseen_test}

### `curated/twitter/v{N}/threads`
`thread_id`, `company`, `in_domain`, `turns` (array of {role, text, created_at}, masked), `n_turns`, `started_at`, `ended_at`, `dup_clusters`, `pool` ∈ {train, simulation, dev, test}

### `labeled/twitter_{dev|test}/v{N}` (human)
| Column | Notes |
|---|---|
| `item_id` | `<thread_id>:<prefix_len>` |
| `thread_id`, `company`, `in_domain` | bootstrap unit and slices |
| `prefix_text` | transcript at the decision point (ends with a customer turn) |
| `labels` | business labels that apply (may be empty) |
| `none_applies` | bool |
| `insufficient_info` | bool |
| `annotator`, `second_annotator`, `adjudicated` | provenance |
| `guide_version` | |

### `labeled/twitter_teacher/v{N}`
Same label columns as the human sets, plus `teacher_model`, `prompt_hash`, `guide_version`, `raw_response`. Pool is always `train`.

### `features/m1_multilabel/v{N}`
`text`, `targets` (map business label → 0/1), `source` ∈ {bitext, teacher, production}, `is_out_of_scope` (all targets 0), `weight`, `pool`. Bitext targets come from the mapping; an intent that maps to a label is never a negative for it.

## 4. Operational tables (Postgres `tp`)

### `prediction_log` (one row per S1 question)
| Column | Notes |
|---|---|
| `id`, `created_at`, `request_id` | |
| `raw_hash`, `conversation_key` | match keys |
| `question_key`, `question_kind` | kind ∈ {label, priority, condition_rejected} |
| `label_name`, `label_description` | nullable |
| `label_mapped` | bool; false → returned 0 |
| `raw_score`, `calibrated_prob`, `returned_score` | label questions |
| `choice`, `confidence` | priority |
| `model_name`, `model_version`, `input_view` | |
| `latency_ms`, `stage_latencies` (jsonb) | |
| `is_repeat` | same `raw_hash` within the cache window |
| `error` | nullable; set when the fail-safe answer was returned |

The zero-suggestion rate is computed per `request_id` (no label question with `returned_score` ≥ 0.5).

### `webhook_event`
`id`, `received_at`, `delivery_id` (unique), `event`, `account_id`, `conversation_id`, `signature_ok`, `meaningful` (passes the diff filter), `raw_body` (bytes, for signature checks), `payload` (jsonb), `processed_at`.

### `labeled_conversation` (observed)
`id`, `account_id`, `conversation_id`, `finalized_at`, `final_labels`, `final_priority`, `team_id`, `transcript` (normalized), `decision_prefixes` (jsonb: label → prefix text at the time it was applied), `label_source` (jsonb: label → {source ∈ accepted_inferred | added_independently | automation | unknown, confidence}), `pool`.

### `suggestion_outcome` (inferred)
`id`, `prediction_id`, `conversation_id`, `match_type` ∈ {time_window, time_window_hash_checked}, `match_confidence`, `label_name`, `outcome` ∈ {accepted_inferred, added_independently, automation, unknown}, `decided_at`.

Dropped links (several candidate requests in the window) are counted in a `match_stats` table per day: `candidates`, `linked`, `dropped_ambiguous`, `unmatched`.

### `routing_log` (phase 3)
`id`, `created_at`, `conversation_id`, `inputs` (jsonb: `M1Output`), `proposed_team_id`, `action` ∈ {assigned, skipped_low_conf, skipped_already_assigned}, `outcome_reassigned`, `first_response_s`.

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
