# TicketPilot

**Specialized, self-hosted triage models for [Chatwoot](https://github.com/chatwoot/chatwoot), with a reproducible data, evaluation and retraining pipeline.**

TicketPilot trains small models for the classifier API that Chatwoot's label and priority suggestions call, serves them next to a Chatwoot installation, records what agents do with the suggestions, and retrains through an evaluation gate with rollback. It plugs into Chatwoot through interfaces Chatwoot already has, so Chatwoot itself is not modified.

At its core this is an **ML systems engineering** project: training models *and* operating them. That covers:
- data pipelines and evaluation isolation;
- LLM-assisted labeling, validated against an independent panel of other LLMs;
- training, serving, feedback capture, monitoring and retraining.

All of it is built around an existing product with real constraints: an undocumented API contract, a 15-second timeout, a fixed 0.5 display threshold and privacy. The model is one component; the system around it is most of the work.

> **Status (2026-12-14):** design v3.3 (DOC2: no human annotation; an LLM reference panel labels dev and test). A0–A4 done: S1 contract, shared text preprocessing and a keyword-baseline `tp-api`. Integration verified on Chatwoot v4.19.0 Community Edition: [Spike 1 results](spikes/s1-integration/RESULTS.md). Next: the B0 access guard, then S2a; see [implementation plan](docs/implementation-plan.md) and [spikes](docs/spikes.md).

## What it does

| | Capability | Scope in v1 (Nov 2026) | Later |
|---|---|---|---|
| M1 | **Label suggestions** for a declared label set | a small encoder distilled from LLM labels and evaluated against reference labels from two other LLMs, compared with keyword, TF-IDF and zero-shot baselines; zero suggestions allowed | label generalization if experiments support it |
| M1 | **Priority suggestion** | transparent **heuristic** rules, reported as such | a trained model only after independent (panel) priority labels exist |
| M1 | AI conditions in automation rules | **not supported by design**: answered with an error, which Chatwoot treats as "condition not met" | only for explicitly scoped semantics |
| M2 | **Routing** to a team | — | configured label → team proposals; automatic writes only with verified atomic protection for human assignments |
| M3 | **Grounded reply drafts** | — | local LLM + retrieval over the account's reviewed Help Center articles |
| M4 | Escalation risk | — | optional offline experiment on a clearly named proxy target |

## Why it matters

- **A gap in the open ecosystem.** Chatwoot's label and priority suggestions call a proprietary decision API (`/v1/systemone`, `noul` and `choice` questions). Generic local LLM servers do not speak it. TicketPilot is an open, self-hostable implementation of that contract, backed by trained models.
- **Feedback quality, not just feedback.** Agent actions are captured, but the system distinguishes what it *observed* (final labels) from what it *infers* (whether a label came from a suggestion). This matters because accepted suggestions can teach a model its own mistakes.
  Missing labels stay unknown; training candidates carry per-label evidence for the exact decision prefix and a traceable conversation revision.
- **Verifiable change.**
  - Every model is compared with baselines on real conversations labeled by an independent LLM reference panel, with confidence intervals.
  - It is promoted only through a non-inferiority gate on dev decisions with fold-isolated calibration and thresholds. Promotion and rollback switch a complete inference bundle.
  - The frozen test set is read only for milestone reports, and every read is logged.
- **Distillation, tested rather than assumed.** A small model trained on validated LLM labels must beat a zero-shot baseline and stay close to an LLM reference at a fraction of its cost and latency. If it does not, that is the reported result. Spike S2a checks this on a small sample before the data pipelines are built.

## Scope and limits (v1)

- **Deployment:** a single Chatwoot deployment with a single account; English; a declared label set of about 5–10 labels; Chatwoot v4.19.0 CE pinned.
- **Modeled account:** a retail / e-commerce support team. Evaluation uses the matching companies in the public Twitter customer-support dataset, and the other companies measure false positives only.
- **Evidence:** offline evaluation on held-out conversations labeled by an LLM reference panel, plus replay of public conversations through a real, running Chatwoot instance. In phase 2, if Spike S7 shows a measurable drop, a controlled company-shift experiment through the retraining loop, measured on reference labels.
- **No human labels.** Dev and test labels come from two LLMs from different providers, neither of them the teacher; only labels both agree on are scored ([data.md](docs/data.md) §3). Every quality number is therefore agreement with that panel, not accuracy against ground truth: errors shared by all the LLMs are invisible, and scoring only agreed labels favors easier items. Panel agreement and the share of masked labels are reported next to every result.
- **What it is not:** there is no production deployment in v1, and no claim of user impact.

## How it plugs into Chatwoot

| Surface | Direction | Used by |
|---|---|---|
| S1 Decision API (`/v1/systemone`) | Chatwoot → TicketPilot | M1 |
| S2 OpenAI-compatible chat completions | Chatwoot → TicketPilot | M3 |
| S3 Webhooks | Chatwoot → TicketPilot | feedback; M2 trigger |
| S4 REST API | TicketPilot → Chatwoot | feedback (fetch transcripts); M2 actions |

Setup requires writing Chatwoot installation configs to its database (environment variables are ignored on a fresh install). Details: [docs/chatwoot-integration.md](docs/chatwoot-integration.md).

To run it locally (Docker): `make up && make setup-chatwoot`, then open `http://localhost:3000` with the demo login from `infra/.env`. See [infra/README.md](infra/README.md).

## Documents

| Document | What it covers |
|---|---|
| [docs/design.md](docs/design.md) | Product design: users, problem, value, feedback, success metrics, risks |
| [docs/architecture.md](docs/architecture.md) | Components, request flows, models, evaluation layers, serving, monitoring |
| [docs/chatwoot-integration.md](docs/chatwoot-integration.md) | The four integration surfaces, verified against Chatwoot v4.19.0 |
| [docs/data.md](docs/data.md) | Datasets, label set, reference labeling, teacher labeling, pools and splits |
| [docs/interfaces.md](docs/interfaces.md) | Internal schemas, logs, configs, naming |
| [docs/spikes.md](docs/spikes.md) | Time-boxed experiments with decision rules fixed in advance |
| [docs/implementation-plan.md](docs/implementation-plan.md) | Milestones and tasks with acceptance criteria |
| [docs/roadmap.md](docs/roadmap.md) | Phases, status, test-set read ledger, decisions log |
| [AGENTS.md](AGENTS.md) | Rules for coding agents working in this repository |

## Repository layout (planned)

```
ticketpilot/
├── AGENTS.md, CLAUDE.md
├── pyproject.toml, Makefile
├── configs/           # YAML: pools, taxonomy, label mapping, teacher, training, serving
├── data/              # local data zones (git-ignored)
├── docs/
├── infra/             # docker-compose (Chatwoot v4.19.0 CE + TicketPilot), setup scripts
├── scripts/           # developer tools (e.g. Spike 1 fixture redaction)
├── spikes/            # time-boxed experiments and their results (raw logs git-ignored)
├── src/ticketpilot/
│   ├── contracts/     # pydantic models for every interface
│   ├── text/          # normalization and input views shared by training and serving
│   ├── etl/           # Spark jobs
│   ├── teacher/       # LLM labeling of public training data
│   ├── triage/        # M1
│   ├── routing/       # M2
│   ├── drafting/      # M3
│   ├── feedback/      # webhook intake, observed labels, inferred outcomes
│   ├── serving/       # FastAPI app
│   ├── eval/          # evaluation suite, test-set guard
│   ├── registry/      # MLflow helpers, promotion gate
│   └── sim/           # replay driver and simulated agents (pipeline tests only)
└── tests/             # incl. redacted Chatwoot fixtures
```
