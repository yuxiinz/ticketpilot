# `ticketpilot.serving`

`tp-api`, the FastAPI app: `POST /v1/systemone` (S1), `POST /webhooks/chatwoot` (S3), `/healthz`, `/metrics`.

- Fail safe per surface: label questions return 0 for every label on internal error; condition questions return HTTP 422; the priority heuristic always answers.
- Labels missing from `configs/label_mapping.yaml` return 0 and are logged as unmapped.
- Later: one complete inference bundle pinned per request, bundle/question-aware cache, durable prediction logging.

Spec: [docs/architecture.md F1, F2, §8](../../../docs/architecture.md), [docs/chatwoot-integration.md](../../../docs/chatwoot-integration.md). `api.py` (A4): `create_app(settings)`, `app_from_env()` for an ASGI server. Tasks: A4, E1, E2, E3.
