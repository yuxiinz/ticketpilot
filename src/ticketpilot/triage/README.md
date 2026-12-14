# `ticketpilot.triage`

M1: label suggestions over the declared business-label set and the priority heuristic.

- Model families: `keyword`, `tfidf_lr`, `zero_shot`, `encoder_multilabel` (main model), `llm_reference` (offline only).
- Trainable families use masked per-label targets: an unknown label never becomes a negative.
- Base models train on training data only; dev makes every choice through fold-isolated calibration and thresholds; runs log to MLflow.
- Priority is a documented heuristic in v1, reported as such.

Spec: [docs/architecture.md §4](../../../docs/architecture.md). `keyword.py` and `priority.py` (A4) serve the phase-0 baseline and the heuristic priority. Tasks: A4, D2, D3, D4, E11.
