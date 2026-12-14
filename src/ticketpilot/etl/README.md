# `ticketpilot.etl`

Spark jobs (PySpark 3.5, local session) that build the versioned Parquet zones under `data/`: Bitext and Twitter curation, CSV-safe parsing and thread reconstruction, masking, near-duplicate clustering, pool assignment from `configs/pools.yaml`, leakage checks, sealed fingerprint indexes and the M1 feature export.

- The Twitter file contains line breaks inside fields: parse it as CSV, never by lines.
- Pools come only from `configs/pools.yaml`; v1 is frozen. A failed leakage check fails the job.
- Protected test partitions and sealed indexes go through the B0 access guard (`ticketpilot.eval`).

Modules: `common.py` (B1): local Spark session, leakage checker, dataset manifest writer, sealed fingerprint-index writer.

Spec: [docs/data.md](../../../docs/data.md), [docs/interfaces.md §3](../../../docs/interfaces.md). Tasks: B1, B2, B3, C3.
