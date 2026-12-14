# `ticketpilot.eval`

Evaluation suite and the access guard for protected data.

- `access.py` (B0, implemented) is the **only** code path to frozen test data, configured by `configs/data_access.yaml`. `report(milestone, …)` requires a permitted milestone and appends to the ledger in `docs/roadmap.md` before any data is opened; the entry is kept on failure. Build cannot reopen a frozen identity; audit sees only sealed, label-free indexes and returns candidate-side exclusions; ordinary code reads through `open_development`, which refuses protected paths and copies of frozen files.
- Metrics (shown precision, coverage, recall@3, zero-suggestion correctness, calibration), thread-level bootstrap intervals, the shared display policy and fold-isolation helpers; JSON and Markdown reports.
- Replay evaluation is supplementary and never described as production evidence.

Spec: [docs/architecture.md §7](../../../docs/architecture.md), [docs/data.md §5](../../../docs/data.md). Tasks: B0, D1, D4, E7.
