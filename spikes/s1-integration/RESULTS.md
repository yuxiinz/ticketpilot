# Spike 1: Chatwoot integration (results)

Date: 2026-10-21. Raw evidence: `stub/logs/requests.jsonl`, frozen at 85 lines (20 S1, 3 S2, 58 webhooks, 4 other paths: `/`, `/favicon.ico`, `/ping`), SHA-256 `d93cd2bf56a8d8e4133a898d52335a712bf5795c5ffa46658a7935eb60a92c15`. The last T6 re-runs were recorded after the first draft of this file; the counts above include them. The log contains bearer tokens, so it is never committed; redacted fixtures are produced by task A2.

## Environment

- Image `chatwoot/chatwoot:v4.19.0-ce` (community edition, first release containing the classifier and AI conditions), Docker Desktop on macOS.
- Stub (`stub/stub.py`, FastAPI on the host) reached from containers at `http://host.docker.internal:8000`.

## Setup facts learned (must go into infra/README.md)

1. **S1 endpoint and key must be written to the database; environment variables are ignored on a fresh install.** `db:chatwoot_prepare` seeds every key of `installation_config.yml`, including `CAPTAIN_OPENROUTER_*`, with an empty value. `GlobalConfigService.load` then finds the empty row and never uses the env var (`first_or_create` does not update). Fix: set `InstallationConfig` rows from the Rails console, then `GlobalConfig.clear_cache`.
2. S2 (`CAPTAIN_OPEN_AI_ENDPOINT`, `CAPTAIN_OPEN_AI_API_KEY`) is also database-only.
3. `captain_classifier` is off by default; `Account#enable_features!('captain_classifier')` enables it on CE. `captain_tasks` is on by default.
4. Webhooks to private addresses are blocked unless `SAFE_FETCH_ALLOW_PRIVATE_NETWORK=true`.
5. The label/priority suggestion buttons appear only after a page reload once the flag is enabled.

## Test results

| # | Test | Result |
|---|---|---|
| T1 | Label suggestions served by TicketPilot | **Pass.** One request with one `noul` question per account label; UI showed the label the stub scored 0.9 |
| T2 | Priority suggestion | **Pass.** Separate request with one `choice` question; UI showed `high` |
| T3 | Accept suggestions → webhook | **Pass.** `conversation_updated` with `labels`, `priority`, and `changed_attributes` (`label_list`, `priority` with previous/current) |
| T4 | Manual label remove, priority change, team assignment, resolve/reopen | **Pass.** `conversation_updated` with `label_list` / `priority` / `team_id` / `status` diffs; resolve/reopen also emit `conversation_status_changed` (with `changed_attributes: null`) |
| T5 | Reply suggestion via S2 | **Pass.** `POST /v1/chat/completions`, `stream: false`, draft shown in UI. See notes |
| T6 | AI condition in automation rule | **Pass**, table below |
| T7 | Webhook signing headers | **Headers present** on all 58 deliveries (`X-Chatwoot-Signature`, `X-Chatwoot-Timestamp`, `X-Chatwoot-Delivery`). The signature was **not recomputed**: the stub stored parsed JSON, not the raw body (S1b T12) |
| T8 | Burst of 5 customer messages | 5 webhooks **out of order** (burst 5 delivered before burst 4); 5 S1 condition requests within 0.35 s |

### T6: rule action "add label bug", event "message created"

| Stub answer | Detects | Does not detect |
|---|---|---|
| `yes` (noul 0.9) | fires | not fired (re-run with the label removed first) |
| `no` (noul 0.1) | not fired | fires |
| `error` (HTTP 422) | not fired | **not fired** |

Evidence per cell (log line numbers): the "does not detect" + `no` cell fired at 03:21 (request line 55, label added line 56). One more "does not detect" message labeled `no` was sent at 03:26 (line 84) and was **not** followed by a label change before the log ends. The stub does not log its own answers or mode, so it cannot be shown whether it was running in `no` mode at that moment. The table keeps the 03:21 result; S1b repeats this cell with answer logging.

An error makes Chatwoot treat the condition as unmet for both operators, whereas `noul: 0` would make "does not detect" rules fire. **Unsupported condition questions must be answered with an error, not with 0.**

## Payload facts (S1)

- `model` is always `jev-latest`.
- Label questions carried **only the label name** (`{"name": "billing"}`). The test labels had no descriptions, and Chatwoot omits empty descriptions (`compact_blank`). A label *with* a description was not recorded (S1b T13).
- Label and priority suggestions send `state.conversation` only. AI conditions also send `customer_context` (empty here) and `latest_message`.
- **For condition requests, the transcript is read when the job runs, not when the message arrived.** In the burst, the request for "burst 1" already contained "burst 2" as the last transcript message, and requests arrived in a different order from the messages. `latest_message` is the message to judge; the transcript can contain *later* messages. Whether label-suggestion requests behave the same way was not tested (S1b T14).
- Only customer (incoming) messages triggered the condition rule.

## Payload facts (S2)

- `model: gpt-4.1-mini` (from Chatwoot's feature router); `stream: false`; bearer key sent.
- System instructions use the **`developer` role**, not `system`. The gateway must accept or map it.
- The user message is a formatted transcript that **includes the conversation ID** (`Conversation ID: #1`) and channel. Draft logs can be joined to conversations exactly.
- Follow-up refinement sends the previous draft as `assistant` plus the agent's instruction as `user`. This is an extra feedback signal (the agent asked for a change).
- UI: the Accept button stayed disabled until a follow-up was sent (it waits for a transition-end event). Possibly caused by the stub answering instantly; re-test with an artificial delay before reporting upstream.

## Payload facts (S3 webhooks)

- Event counts: `contact_updated` 20, `message_created` 20, `conversation_updated` 14, `conversation_status_changed` 2, `contact_created` 1, `conversation_created` 1.
- `conversation_updated` carries labels, priority, status, team and `changed_attributes`. Its `messages` field usually holds **only the latest message** (13 of 14 events had one message), so the full transcript must be fetched through S4. (An earlier draft of this file said `messages` was empty; that was wrong.)
- Many `conversation_updated` events are bookkeeping only (`updated_at`, `waiting_since`, `first_reply_created_at`). Filter on the attributes that matter.
- Accepting a suggested label produces exactly the same event as adding it by hand, and **a label added by the T6 automation rule also produces the same event**. The payload carries no actor, so suggestion outcomes must be inferred (Path B) and automation must be excluded by convention or identified another way.
- `message_created` IDs have gaps that coincide with rule-added labels and manual label removals. These are probably activity messages; whether they identify the actor is checked in S1b T10.
- `contact_updated` fires on every message; ignore it.
- Deliveries are not ordered; use message IDs / timestamps and `X-Chatwoot-Delivery` for de-duplication.

## Implications for the architecture

1. Integration through S1–S3 works on Chatwoot v4.19.0 CE without code changes. Pin this version. S4 was not exercised.
2. Setup must write `InstallationConfig` rows; document in `infra/README.md` and automate with a Rails runner script.
3. M1 must handle labels **without descriptions** (name only) as the default case.
4. Condition handling (if ever supported) must judge `latest_message` and must not assume the transcript ends with it.
5. S1 must tolerate concurrent requests.
6. M3 feedback can join drafts by conversation ID from the S2 prompt; the follow-up turn is an extra preference signal.
7. The webhook consumer must verify signatures on the raw body, de-duplicate on delivery ID, re-order by message ID, and filter no-op updates.
8. Automation-added labels are indistinguishable from manual ones in webhooks.

## Still open → Spike S1b

See [docs/spikes.md](../../docs/spikes.md#s1b-integration-re-test): T9 transcript rebuild via S4 and hash comparison; T10 actor of label changes; T11 programmatic triggering of suggestions; T12 HMAC on the raw body; T13 description payload; T14 label-suggestion transcript timing; T6b repeat of the ambiguous T6 cell; T5b draft send / edit / discard traces.
