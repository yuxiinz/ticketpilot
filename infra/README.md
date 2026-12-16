# `infra/`

The phase 0 stack (task A5): Chatwoot `v4.19.0-ce` (rails, sidekiq, Postgres with pgvector, Redis), `tp-api` built from this repository, and `tp-db`. Chatwoot's code is never modified; it is configured through `InstallationConfig` rows and its own models.

```bash
make up              # generate infra/.env, prepare Chatwoot's database, start everything
make setup-chatwoot  # point Chatwoot at tp-api, enable the classifier, create webhook, labels, demo login
make down            # stop (volumes are kept)
```

Open `http://localhost:3000` (or `CHATWOOT_HOST_PORT`), log in as `CHATWOOT_ADMIN_EMAIL` with `CHATWOOT_ADMIN_PASSWORD` from `infra/.env`, open the demo conversation and click ✨ next to Labels or Priority.

## Files

| File | Purpose |
|---|---|
| `docker-compose.yaml` | the services; published ports bind to 127.0.0.1 only (`CHATWOOT_HOST_PORT`, `TP_API_HOST_PORT`) |
| `.env.example` | template for `infra/.env`; `scripts/make_env.py` fills `__GENERATE__` secrets and keeps existing values on reruns |
| `setup_chatwoot.rb` | Rails runner script run by `make setup-chatwoot`; idempotent, prints no secrets |
| `tp-api.Dockerfile` | `tp-api` image from the locked dependencies; the build context is limited by the root `.dockerignore`, so `data/` never enters it |

`infra/.env` holds every secret and the demo login. It is created with mode 0600 and ignored by git.

## Setup facts (Spike 1, verified on v4.19.0 CE)

1. **Installation configs must be written to the database.** `db:chatwoot_prepare` seeds every key with an empty value, and `GlobalConfigService.load` then ignores environment variables. `setup_chatwoot.rb` writes `CAPTAIN_OPENROUTER_DECISION_MODEL_ENDPOINT` and `CAPTAIN_OPENROUTER_API_KEY` (S1), `CAPTAIN_OPEN_AI_ENDPOINT` and `CAPTAIN_OPEN_AI_API_KEY` (S2), then calls `GlobalConfig.clear_cache`. Chatwoot appends `/v1/systemone` (S1) and `/v1` (S2) to the base URL `http://tp-api:8000`.
2. `captain_classifier` is off by default; the script calls `Account#enable_features!('captain_classifier')`. `captain_tasks` (Copilot) is on by default.
3. Webhooks to private addresses such as `tp-api` need `SAFE_FETCH_ALLOW_PRIVATE_NETWORK=true`.
4. The webhook is an **account** webhook with TicketPilot's secret (`TP_WEBHOOK_SECRET`), never the API inbox's URL.
5. The suggest buttons appear only after a page reload once the classifier is enabled.

## What does not work yet

- `tp-api` has no webhook intake until phase 2, so deliveries to `/webhooks/chatwoot` get 404 and Chatwoot logs them as failed. A stub that answered 2xx without storing would lose events; the processing rule is "success only after the event is committed" (chatwoot-integration S3).
- S2 (`/v1/chat/completions`, Copilot drafts) is phase 3; Copilot requests fail until then.
- `tp-db` runs, but no code connects to it yet.
- Labels are name-only (`configs/label_mapping.yaml` v0), as Chatwoot sends them without descriptions.
