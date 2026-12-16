# Chatwoot integration surfaces

**Target version: Chatwoot v4.19.0 Community Edition** (`chatwoot/chatwoot:v4.19.0-ce`, released 2026-10-20), the first release that contains the classifier and AI conditions. Earlier releases do not have them. Facts below come from the source at that tag and from recorded traffic in [Spike 1](../spikes/s1-integration/RESULTS.md) (marked **verified**). Items still to check are marked **S1b** (the Spike 1 re-test, [spikes.md](spikes.md#s1b-integration-re-test)). Re-run the Spike 1 checklist on every Chatwoot upgrade. Contract-test fixtures are redacted copies of the recordings (tokens removed), in `tests/fixtures/chatwoot/`.

| | Surface | Direction | Used by |
|---|---|---|---|
| S1 | Decision API `POST /v1/systemone` | Chatwoot → TP | M1 |
| S2 | OpenAI-compatible `POST /v1/chat/completions` | Chatwoot → TP | M3 |
| S3 | Account webhooks | Chatwoot → TP | feedback, M2 trigger |
| S4 | REST API | TP → Chatwoot | feedback (transcripts), M2 actions |

## Setup (verified)

1. **Installation configs must be written to the database.** `db:chatwoot_prepare` seeds every key in `installation_config.yml` with an empty value. `GlobalConfigService.load` then finds the empty row and ignores environment variables (`first_or_create` never updates an existing row). Set these four keys with a Rails runner script, then `GlobalConfig.clear_cache`:
   - `CAPTAIN_OPENROUTER_DECISION_MODEL_ENDPOINT` (S1 base URL; Chatwoot appends `/v1/systemone`)
   - `CAPTAIN_OPENROUTER_API_KEY` (S1 bearer token)
   - `CAPTAIN_OPEN_AI_ENDPOINT` (S2 base URL; Chatwoot appends `/v1`)
   - `CAPTAIN_OPEN_AI_API_KEY` (S2 bearer token)
2. Enable the feature per account: `Account#enable_features!('captain_classifier')`. `captain_tasks` (Copilot) is on by default. Reload the dashboard afterwards.
3. Webhooks to private addresses require `SAFE_FETCH_ALLOW_PRIVATE_NETWORK=true` in Chatwoot's environment.
4. Configure an account webhook (Settings → Integrations → Webhooks) with a secret. Do not set the webhook URL on the API inbox; that one is for channel delivery.

Steps 1, 2 and 4 are automated by `make setup-chatwoot` (`infra/setup_chatwoot.rb`); step 3 is set in `infra/.env.example`. See [infra/README.md](../infra/README.md).

## S1. Decision API (M1)

### Callers

| Caller | Question type | How Chatwoot uses the answer |
|---|---|---|
| Label suggestions (agent clicks ✨ next to Labels) | one `noul` per account label not already applied | shows labels with score ≥ 0.5, top 3 |
| Priority suggestion (agent clicks ✨ next to Priority) | one `choice` | shows the choice if it differs from the current priority; **confidence is ignored by the UI** |
| AI conditions in automation rules | one `noul` per condition | "detected" if ≥ 0.5 |

Labels and priority are separate requests. Suggestions are **on demand**: nothing is requested unless an agent clicks. Whether the dashboard endpoint behind the suggest button can be called with an API token (needed to drive replay) is checked in **S1b**.

Offline evaluation and Path B use the same candidate/cutoff/top-3 policy as this client. Exact tie ordering is still unverified and is checked in **S1b T15**; do not invent it. Log the ordered question payload and expected shown ranks. An expected shown rank is not evidence that the browser displayed a suggestion.

### Request (verified)

```json
{
  "model": "jev-latest",
  "state": {
    "conversation": { "messages": [ { "sender": "customer", "text": "I was charged twice for order 1043, I want a refund" } ] }
  },
  "questions": {
    "0": { "type": "noul",
           "instructions": { "label": { "name": "billing" },
                             "question": "Does `label` describe what the customer is asking about or reporting in `conversation.messages`?" },
           "criteria": { "true": "...", "false": "..." } },
    "priority": { "type": "choice", "instructions": "How urgently ...", "criteria": { "urgent": "...", "high": "...", "medium": "...", "low": "..." } }
  }
}
```

- **Label description is omitted when empty** (verified: labels without descriptions arrive as `{"name": ...}` only). v1 treats name-only labels as the default case. The payload shape for a label *with* a description has not been recorded yet (**S1b**); until then the contract allows an optional `description` string.
- Transcript: chronological, at most 20 latest public customer/agent messages, about 60,000 characters total; private notes excluded.
- **The transcript is read when the job runs, not when the triggering message arrived.** Verified for condition requests in a 5-message burst: the request for message 1 already contained message 2, and requests arrived out of order and concurrently (5 within 0.35 s). Whether label-suggestion requests behave the same way is checked in **S1b**.
- Condition requests add `customer_context` and `latest_message`; their instructions are `{ "description": ..., "question": ... }`. Only incoming (customer) messages triggered the "message created" rule (verified).

### Response

```json
{ "model": "ticketpilot-m1@3",
  "answers": { "0": { "type": "noul", "noul": 0.87 },
               "priority": { "type": "choice", "choice": "high", "confidence": 0.74 } },
  "usage": { "input_tokens": 0, "output_tokens": 0 } }
```

Every question key must be answered. Non-2xx responses surface as an error toast for suggestions.

### Failure behavior (verified, T6)

| Answer to a condition | "Detects" rule | "Does not detect" rule |
|---|---|---|
| `noul` ≥ 0.5 | fires | does not fire |
| `noul` < 0.5 | does not fire | **fires** |
| HTTP error | does not fire | does not fire |

TicketPilot returns **HTTP 422 for any request containing condition questions** in v1.

## S2. OpenAI-compatible chat completions (M3)

Verified request from "suggest reply":
- `{"model": "gpt-4.1-mini", "messages": [...], "stream": false}` with a bearer token. The model name comes from Chatwoot's feature router; the gateway maps any name to its served model.
- Instructions use the **`developer` role** (not `system`). The gateway must accept it, or map it to `system` for servers that do not.
- The `user` message is a formatted transcript that includes **`Conversation ID: #N`** and the channel, so drafts can be joined to conversations exactly.
- Follow-up refinement resends the previous draft as an `assistant` message plus the agent's instruction as `user`.
- UI: "Accept" (or ⌘+Enter) moves the draft into the editor; "Discard" drops it. Both are front-end analytics events only and are not visible to TicketPilot. Observed issue: the Accept button stayed disabled until a follow-up was sent, possibly because the stub answered instantly. Re-test with realistic latency before reporting upstream.
- Other Copilot tasks (rewrite, summarize) use the same endpoint and are passed through without retrieval.

## S3. Webhooks (verified)

- Signed: `X-Chatwoot-Timestamp`, `X-Chatwoot-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>.<raw body>")>`, `X-Chatwoot-Delivery` (unique ID). The headers were present on all 58 recorded deliveries. The signature itself has not yet been recomputed from the raw body, because the stub stored parsed JSON (**S1b**: store raw bytes and verify once).
- **Not ordered:** in a 5-message burst, the 5th delivery arrived before the 4th. Order by message ID / `created_at`; de-duplicate on the delivery ID.
- `conversation_updated` carries `labels`, `priority`, `status`, `meta.team`, and `changed_attributes` with previous/current values for `label_list`, `priority`, `team_id`, `status`, etc. Its `messages` field usually holds only the **latest** message (13 of 14 recorded events had exactly one), so full transcripts must be fetched through S4. Many updates are bookkeeping only (`updated_at`, `waiting_since`, `first_reply_created_at`) and are filtered out.
- `conversation_status_changed` accompanies resolve/reopen with `changed_attributes: null`.
- `message_created` includes `message_type` (incoming/outgoing), `private`, `content`, `conversation.id`, `sender`.
- `contact_updated` fires on every message; it is ignored.
- Applying a suggested label produces exactly the same event as adding it by hand, and so does a label added by an automation rule (T6). The payload carries no actor. Whether activity messages (the gaps in `message_created` IDs suggest they exist) identify the actor is checked in **S1b**.

**TicketPilot processing requirement (not an upstream guarantee).** Return success only after the verified event and required work commit atomically to Postgres. Deduplicate deliveries and derived effects separately; workers use leases, bounded retries and revision checks (architecture F3). Upstream retry duration and exact label-event ordering are not established by Spike 1. Do not substitute webhook arrival time or the latest message's timestamp for an unverified label-decision timestamp; ambiguous reconstruction is excluded from training.

## S4. REST API (TicketPilot → Chatwoot)

Not exercised in Spike 1; first use is in S1b. Authenticated with a dedicated user's `api_access_token`.

| Action | Endpoint under `/api/v1/accounts/{account_id}` |
|---|---|
| Read messages (paginated) for transcript reconstruction; whether it reproduces the S1 transcript exactly is checked in **S1b** | `GET /conversations/{id}/messages` |
| Read current conversation state before acting | `GET /conversations/{id}` |
| Assign a team (endpoint candidate; atomic conditional behavior unverified) | `POST /conversations/{id}/assignments` `{ "team_id": N }` |
| List labels and teams (config sync) | `GET /labels`, `GET /teams` |

**M2 writes are disabled by default.** G1 must verify an existing atomic conditional-assignment operation before enabling them; the POST above is not evidence of such a guarantee. A GET followed by a POST can overwrite a human change made between them. If no supported conditional operation exists, keep `suggest_only` and log proposals without assignment writes. Do not change Chatwoot's code.

When a conditional operation is verified, preserve existing teams/human assignees, carry the verified precondition on every attempt, and treat failed preconditions as conflicts. Track an action key; on timeout or ambiguous 5xx, reconcile state before retrying with bounded backoff. Local idempotency cannot by itself prevent concurrent human changes.

## The missing conversation ID in S1

S1 requests carry neither a conversation ID nor an account ID. Consequences:
- Final state remains observable through S3 + S4, but training eligibility depends on exact-prefix evidence and annotation scope; uncertain attribution can restrict eligibility or weight. Missing labels are not negatives.
- Suggestion outcomes are inferred by a time-window join between label changes and logged requests, checked by transcript hash where the S1 transcript can be rebuilt from S4 (architecture F3, Path B). Ambiguous matches are dropped and confidence is recorded.
- Multi-account deployments are out of scope until identity is available.

Upstream proposal, to raise as an issue first per Chatwoot's contributing guide: include `conversation_id` and `account_id` in the S1 `state`.
