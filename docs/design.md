# Product design

Follows the "specifying the design" template from the ML Systems Engineering and Operations course notes (Fund, ch. 1): background, value proposition, solution, feedback, success, feasibility.

## 1. Background

**Host system.** [Chatwoot](https://github.com/chatwoot/chatwoot) is an open-source, self-hostable customer support platform (an alternative to Zendesk / Intercom / Salesforce Service Cloud). TicketPilot targets **v4.19.0 Community Edition**, the first release that includes label and priority suggestions and AI conditions in automation rules.

**Users.** Support agents (label, prioritize, reply), admins (define labels, teams, rules), customers (indirectly affected).

**Current workflow with Chatwoot's Captain Classifier.**
- The agent opens a conversation and **clicks** a suggest button next to "Labels" or "Priority". Suggestions are on demand, not automatic.
- Chatwoot sends the transcript to its decision endpoint, which asks one yes/no (`noul`) question per account label, or one multiple-choice (`choice`) question for priority.
- Labels scoring ≥ 0.5 are shown (top 3). The agent clicks to apply them or dismisses them; the dismissal is not recorded on the server.
- The hosted endpoint is an LLM service reached through OpenRouter. The feature is off by default.

**Pains that remain.**
1. Self-hosted teams that want these features must send conversations to a third-party service. Generic local LLM servers cannot replace it, because the decision API is Chatwoot-specific. Requests for local or open models are open in the tracker (#12150, #13543, #14903).
2. Nothing is learned from agents, and the quality of suggestions is not measured.
3. Assignment is round-robin or load-based and ignores content.

## 2. Value proposition

**Product (v1).** A self-hosted service that implements Chatwoot's decision API with a small trained model for a declared label set, plus heuristic priority. It logs every suggestion, captures agent actions, and retrains through a gated, reversible pipeline.

**How the model is built.** A strong LLM, prompted with a written annotation guide, labels public customer-support conversations. Its labels are validated against an independent reference panel of two other LLMs; there is no human annotation in v1. A small encoder is trained on them (distillation) and served on CPU next to Chatwoot. The model in the deployment never sends conversation text outside.

**Baselines.**
- Keyword rules (non-ML).
- TF-IDF + logistic regression (simple ML).
- A **zero-shot** NLI classifier that needs no training.
- A local 7–8B LLM answering the questions directly (offline reference).
- Chatwoot's hosted classifier (incumbent, optional benchmark).

**Why ML.** Customers describe the same request in many ways; keyword rules are brittle.

**Why a trained small model.** This is a hypothesis to test, not an assumption; Spike S2a tests it on a small sample before the data pipelines are built. The trained model has to beat the zero-shot baseline on quality, and to stay close to the LLM reference at much lower cost and latency on CPU. If it does not, the result is reported and the simpler option ships.

**What this is not.** It does not claim to understand any label a business could invent. Generalization beyond the declared label set is an experiment, not a promise.

## 3. Solution

**Feature type** (course taxonomy): complementary, augmentation, visible, reactive (on demand).

**Happy path.** Agent clicks suggest → Chatwoot calls TicketPilot → TicketPilot scores requested labels and returns decision scores → Chatwoot shows up to three with scores ≥ 0.5 → the agent applies or ignores them → TicketPilot later observes the final labels.

**Roles.** The model proposes; the agent decides. Nothing is applied automatically in v1.

**Constraints.**
- Latency: Chatwoot's client times out at 15 s (3 s to connect). TicketPilot's own target is p95 ≤ 2 s for label suggestions with up to 5 concurrent requests on 4 vCPU; Spike 4 checks it ([spikes.md](spikes.md)).
- Privacy: no production conversation text leaves the deployment. Only the public Twitter dataset is sent to the teacher LLM.
- Single deployment, single account in v1. The S1 request carries no account ID, so multi-tenant use needs an identity mechanism first.
- Declared label set: labels the model was not trained for get a score of 0 and raise an alert.

**Uncertainty and the 0.5 threshold.** Chatwoot shows a label if the returned number is ≥ 0.5. TicketPilot treats that number as a **decision score** and keeps two things separate:
- a calibrated probability, which is logged;
- a display decision at an operating point chosen on dev: the highest coverage at which the lower bound of shown-suggestion precision still meets the target.

The operating point is mapped to 0.5. When no label passes, the agent sees no suggestions; the zero-suggestion rate is monitored.

Dev evaluation holds out each outer fold from both calibration and threshold selection, and reproduces the candidate/top-3 display policy. Release parameters are fitted on all dev afterward. Promotion and rollback switch the complete inference bundle, including preprocessing, label mapping, calibration and thresholds.

**Priority.** v1 uses transparent rules and calls them "heuristic priority". The Chatwoot UI ignores the returned confidence and shows any priority that differs from the current one, so priority cannot be withheld.

**Automation conditions.** Not supported in v1. Spike 1 showed that an HTTP error makes Chatwoot treat the condition as unmet for both "detects" and "does not detect", while a score of 0 would make "does not detect" rules fire. TicketPilot therefore answers condition questions with an error.

**Cost of errors.** A confidently wrong label that an agent accepts costs more than a missing suggestion. Precision of shown suggestions is favored over recall.

## 4. Feedback

| Signal | What we actually know | How it is captured | Used for |
|---|---|---|---|
| Final labels / priority / team on a conversation | **Observed.** What the conversation ended with, not necessarily ground truth | `conversation_updated` webhook + transcript fetched via S4 at finalization | training candidates, replay evaluation |
| Whether a final label came from a suggestion | **Inferred**, with a confidence | time-window join of prediction log and webhook events, checked by transcript hash when possible | label weighting, acceptance metrics |
| A label added by an automation rule | **Indistinguishable** from a manual label in the webhook (Spike 1) | excluded by deployment convention; identified from activity messages if Spike S1b shows that is possible | excluded from "agent decided" |
| A suggested label that was not applied | **Unknown** (dismissed, ignored, or not seen) | same join | not used as an explicit negative |
| Reply draft sent as-is / edited / replaced | **Inferred** by comparing the draft (joined by the conversation ID in the S2 prompt) with the next agent message | S2 log + `message_created` | M3 evaluation; preference data later |
| Follow-up instruction to Copilot ("make it shorter") | **Observed** | S2 request | M3 analysis |
| Reassignment to another team | **Observed** | `conversation_updated` (`team_id` diff) | M2 evaluation |

**Known biases.**
- Automation bias: busy agents accept suggestions without checking.
- Labels vary between agents.
- Only conversations where someone clicked suggest have suggestion events.
- Accepted suggestions favor models that agree with the current champion.

The reference for quality is therefore an **independent** set labeled by a panel of two LLMs that are not the teacher, not production labels. Panel labels are not ground truth either: errors that all the LLMs share stay invisible, and only labels the two members agree on are scored. Reports name the metric "agreement with the reference panel" and state its coverage.

Final state is not a complete annotation. Unapplied or removed labels stay unknown unless independently assessed; only evidence for the exact decision prefix supplies a training target. Partial labels are masked, and inferred acceptance never becomes ground truth. Reopen and late events create traceable revisions; training exports use the current eligible revision. Replay quality metrics require complete independent labels, while ordinary partial feedback supports agreement on observed actions only.

Later M2 routing starts in suggestion-only mode. Automatic assignment requires a verified atomic conditional API operation that preserves concurrent human assignments; reading state before writing alone cannot provide that guarantee.

## 5. Success

**Offline evidence (primary in v1).** Real conversations labeled by the reference panel:
- the dev set for every decision;
- the frozen test set for milestone reports only.

Reported with bootstrap confidence intervals (resampling threads) and per-label support:
- precision of shown suggestions;
- coverage, over all conversations and over conversations where some label applies;
- recall@3;
- zero-suggestion correctness when no label applies;
- calibration near the operating point;
- slices: in-domain vs. out-of-domain companies (false positives), label, message length.

**Comparison that justifies training.** `encoder_multilabel` vs. `zero_shot`, `tfidf_lr`, `keyword` and the LLM reference, on quality, latency and cost per request.

**Operational:** p50/p95 latency against the target, error rate, memory, Path B match rate.

**Replay through Chatwoot.** Public conversations from the simulation pool are replayed through a real, running Chatwoot instance. This exercises every surface and the feedback tables under realistic traffic. It shows that the system works end to end; it is **not** evidence of user value, and no effect sizes are claimed from it.

**Controlled shift (phase 2, if Spike S7 shows a measurable drop).** The modeled account starts as a UK grocery retailer, and replayed traffic then switches to Amazon conversations. The experiment measures three things on reference-labeled Amazon conversations: the quality drop, how many loop-collected labels retraining needs to recover, and the before/after difference with paired intervals. The shift is constructed and simulated agents label from validated teacher labels, so this shows that the retraining loop can recover from a shift. It does not show that real agent feedback improves models.

**Failure modes.** Confidently wrong labels that agents accept; labels outside the training distribution; drift after product or policy changes; Chatwoot changing its undocumented API; an admin adding labels the model does not know.

**Guardrails.** If inferred acceptance drops or the zero-suggestion rate moves sharply, alert and investigate. Threshold changes are evaluated on dev and released in a new complete bundle through the gate; rollback activates a prior bundle. Monitoring signals do not mutate the active threshold config directly.

**"Perfect optimization" test.** Optimizing acceptance alone rewards generic, always-acceptable labels. The gate metric is shown-suggestion precision on reference-labeled dev data, with both calibration and thresholds selected outside each evaluated fold, and coverage must not collapse.

## 6. Feasibility

- **Data:**
  - Bitext (labeled, partly synthetic, single-turn) as auxiliary training data.
  - Customer Support on Twitter (real, multi-turn) for teacher-labeled training data and for the reference-labeled dev and test sets, restricted to retail / e-commerce companies.
  - Spike S2a measures coverage, prevalence, teacher quality and whether a student trained on teacher labels beats `zero_shot`, before the data pipelines are built. S2b measures agreement between the two panel models and freezes the label set.
- **People:** one author. No human annotation (DOC2, 2026-12-14): it was the slowest part of the plan, and an independent LLM panel gives a reproducible reference at a few dollars, at the cost of not being ground truth.
- **Measurement:** dev set, frozen test set, replay through Chatwoot. There is no production deployment in v1; a real deployment is an optional later step that starts only if a real account with steady support traffic becomes available.
- **Cost:** teacher labeling of a few thousand prefixes and panel labeling of about a thousand with hosted LLMs; classification models train in minutes on one GPU (NYU HPC / Colab) and serve on CPU.

## 7. Unit economics sketch (to be measured)

- **Unit:** one suggestion request.
- **Value:** agent seconds saved per correctly accepted suggestion.
- **Cost:** CPU time per request on self-hosted hardware, plus amortized training and teacher labeling.
- **Comparison:** the LLM reference's cost per request, and the incumbent's if the optional benchmark is run.
