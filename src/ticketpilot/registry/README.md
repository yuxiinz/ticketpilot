# `ticketpilot.registry`

MLflow helpers, the non-inferiority promotion gate and complete inference bundles.

- The gate runs on fold-isolated dev decisions; a failing or undefined gate rejects.
- Promotion and rollback switch a complete immutable bundle (weights, preprocessing, mapping, calibration, thresholds, display policy), activated atomically. An incompatible or failed load keeps the active bundle.

Spec: [docs/architecture.md F7, §7](../../../docs/architecture.md), `InferenceBundleManifest` in [docs/interfaces.md §1](../../../docs/interfaces.md). Tasks: D2 (tracking), E1.
