# `ticketpilot.text`

The **only** text preprocessing in the project: transcript normalization, PII masking, `raw_hash` (unmasked turns), `conversation_key` (first three messages of the 20-message window) and input views (`full_truncated` in v1, `latest_turn` in phase 2).

Training, evaluation and serving all import this package, so there is one preprocessing path and no training–serving skew (architecture principle 3). The preprocessing version is part of every inference bundle.

Modules: `normalize.py` (window, masks, hashes), `views.py` (input views). Exact rules: [docs/interfaces.md §1](../../../docs/interfaces.md). Task: A3; `latest_turn` in E11.
