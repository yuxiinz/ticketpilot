"""B3 Bitext ETL: curate, cluster, split, and seal the protected test partitions.

Rules (docs/data.md §5, docs/interfaces.md §3, `configs/bitext.yaml`, `configs/leakage.yaml`):

- The raw CSV is read only through a B0 build session and parsed as CSV (fields hold line breaks).
- `text` and `response` use the shared masks (`ticketpilot.text`); `category` is kept as in the
  source, only trimmed. Item IDs are `bitext:<row number>`.
- Leader clustering on `text.word_set`: leaders are visited in SHA-256(salt:id) order and each
  item joins the first earlier leader with Jaccard ≥ threshold, so clusters never merge
  transitively. Identical normalized texts always share a cluster.
- The unseen intents go to `unseen_test` entirely. Every other cluster goes whole to train, dev or
  test, stratified by its leader's intent (clusters ordered by SHA-256(salt:cluster), cut by
  cumulative item count). A seen item in a cluster with a held-out item is put in train and then
  excluded by the B1 leakage check, so no near-duplicate of a protected item is kept.
- Test and unseen-test rows are written only inside their build sessions and frozen with a sealed
  index of label-free fingerprints (exact SHA-256 and MinHash-LSH bands). Train and dev are
  released as ordinary files with a `DatasetManifest`.

The job is plain Python, not Spark: the guard reads and writes bytes, so a Spark reader or writer
would bypass it, and the source has about 27,000 rows.
"""

import argparse
import csv
import hashlib
import io
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ticketpilot.contracts.access import DataAccessConfig, DatasetIdentity
from ticketpilot.contracts.configs import BitextConfig, LeakageConfig, load_yaml_config
from ticketpilot.contracts.datasets import SealedIndexProvenance
from ticketpilot.etl.common import (
    LeakageRow,
    check_leakage,
    exact_fingerprint,
    git_code_version,
    minhash_fingerprints,
    seal_fingerprint_index,
    sha256_file,
    write_manifest,
)
from ticketpilot.eval.access import AccessGuard
from ticketpilot.text import PREPROCESSING_VERSION, collapse_whitespace, mask_pii, word_set

BITEXT_CONFIG = "configs/bitext.yaml"
LEAKAGE_CONFIG = "configs/leakage.yaml"
DATA_ACCESS_CONFIG = "configs/data_access.yaml"

CURATED = "curated/bitext"
TEST_DATASET = "bitext_test"
UNSEEN_DATASET = "bitext_unseen_test"
SPLITS = ("train", "dev", "test", "unseen_test")
PROTECTED_SPLITS = ("test", "unseen_test")
FINGERPRINT_METHOD = "exact_sha256-minhash_lsh"

SOURCE_COLUMNS = ("flags", "instruction", "category", "intent", "response")
COLUMNS = ("id", "text", "intent", "category", "flags", "response", "dup_cluster", "split")
SCHEMA = pa.schema([(name, pa.string()) for name in COLUMNS])


@dataclass(frozen=True, slots=True)
class BitextRecord:
    id: str
    text: str  # normalized customer message
    intent: str
    category: str
    flags: str
    response: str  # normalized reference response


# --- parse and normalize ------------------------------------------------------------------------


def parse_bitext(data: bytes) -> list[dict[str, str]]:
    """Parse the raw CSV (quoted fields may hold line breaks) and number the rows."""
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    missing = [column for column in SOURCE_COLUMNS if column not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"the Bitext CSV lacks the columns {missing}")
    rows = []
    for number, row in enumerate(reader, start=1):
        if None in row or any(row[column] is None for column in SOURCE_COLUMNS):
            raise ValueError(f"Bitext row {number} has the wrong number of fields")
        rows.append({"id": f"bitext:{number:05d}", **{c: row[c] for c in SOURCE_COLUMNS}})
    return rows


def curate(rows: Iterable[Mapping[str, str]]) -> list[BitextRecord]:
    records = []
    for row in rows:
        intent = row["intent"].strip()
        if not intent:
            raise ValueError(f"{row['id']} has no intent")
        records.append(
            BitextRecord(
                id=row["id"],
                text=collapse_whitespace(mask_pii(row["instruction"])),
                intent=intent,
                category=row["category"].strip(),
                flags=row["flags"].strip(),
                response=collapse_whitespace(mask_pii(row["response"])),
            )
        )
    return records


# --- leader clustering --------------------------------------------------------------------------


def _salted(salt: str, key: str) -> tuple[str, str]:
    return hashlib.sha256(f"{salt}:{key}".encode()).hexdigest(), key


def leader_clusters(
    items: Iterable[tuple[str, frozenset[str]]], *, threshold: float, order_salt: str
) -> dict[str, str]:
    """Map each item ID to its leader's ID (the cluster ID).

    Exact: the result equals comparing every item with all earlier leaders. Prefix filtering
    (tokens ranked by global frequency) and a length filter only skip pairs that cannot reach the
    threshold.
    """
    sets: dict[str, frozenset[str]] = {}
    for item_id, tokens in items:
        if item_id in sets:
            raise ValueError("duplicate item ID in the clustering input")
        sets[item_id] = tokens
    t = Fraction(str(threshold))
    frequency = Counter(token for tokens in sets.values() for token in tokens)
    index: dict[str, list[int]] = defaultdict(list)  # prefix token → leader positions
    leaders: list[tuple[str, frozenset[str]]] = []
    empty_leader: str | None = None
    result: dict[str, str] = {}
    for item_id in sorted(sets, key=lambda key: _salted(order_salt, key)):
        tokens = sets[item_id]
        if not tokens:  # two empty sets are identical; an empty set matches nothing else
            empty_leader = empty_leader or item_id
            result[item_id] = empty_leader
            continue
        size = len(tokens)
        ranked = sorted(tokens, key=lambda token: (frequency[token], token))
        prefix = ranked[: size - math.ceil(t * size) + 1]
        chosen = None
        for position in sorted({p for token in prefix for p in index.get(token, ())}):
            leader_id, leader_tokens = leaders[position]
            other = len(leader_tokens)
            if t * other > size or t * size > other:
                continue
            overlap = len(tokens & leader_tokens)
            if overlap >= t * (size + other - overlap):
                chosen = leader_id
                break
        if chosen is None:
            for token in prefix:
                index[token].append(len(leaders))
            leaders.append((item_id, tokens))
            chosen = item_id
        result[item_id] = chosen
    return result


# --- split assignment ---------------------------------------------------------------------------


def assign_splits(
    records: Sequence[BitextRecord], clusters: Mapping[str, str], config: BitextConfig
) -> dict[str, str]:
    """Item ID → split. Clusters stay whole; see the module docstring for the rules."""
    unseen = set(config.unseen_intents)
    missing = sorted(unseen - {r.intent for r in records})
    if missing:
        raise ValueError(f"unseen intents {missing} do not occur in the data")
    by_id = {r.id: r for r in records}
    members: dict[str, list[BitextRecord]] = defaultdict(list)
    for r in records:
        members[clusters[r.id]].append(r)

    splits: dict[str, str] = {}
    strata: dict[str, list[str]] = defaultdict(list)
    for cluster, items in members.items():
        if any(r.intent in unseen for r in items):
            for r in items:
                # Seen copies of a held-out item are excluded by the leakage check afterwards.
                splits[r.id] = "unseen_test" if r.intent in unseen else "train"
            continue
        leader = by_id.get(cluster) or min(items, key=lambda r: r.id)
        strata[leader.intent].append(cluster)

    fractions = {name: Fraction(str(value)) for name, value in config.fractions.items()}
    train_end = fractions["train"]
    dev_end = train_end + fractions["dev"]
    for stratum_clusters in strata.values():
        total = sum(len(members[c]) for c in stratum_clusters)
        position = 0
        for cluster in sorted(stratum_clusters, key=lambda c: _salted(config.split_salt, c)):
            start = Fraction(position, total)
            split = "train" if start < train_end else "dev" if start < dev_end else "test"
            for r in members[cluster]:
                splits[r.id] = split
            position += len(members[cluster])
    return splits


# --- fingerprints and outputs -------------------------------------------------------------------


def protected_fingerprints(
    records: Iterable[BitextRecord], config: LeakageConfig
) -> dict[str, list[str]]:
    """Label-free fingerprints per item: exact SHA-256 first, then the MinHash-LSH bands."""
    return {
        r.id: [exact_fingerprint(r.text), *minhash_fingerprints(word_set(r.text), config.minhash)]
        for r in records
    }


def _parquet(records: Sequence[BitextRecord], clusters: Mapping[str, str], split: str) -> bytes:
    rows = [
        {**asdict(r), "dup_cluster": clusters[r.id], "split": split}
        for r in sorted(records, key=lambda r: r.id)
    ]
    table = pa.Table.from_pylist(rows, schema=SCHEMA)
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink)
    return sink.getvalue().to_pybytes()


# --- the job ------------------------------------------------------------------------------------


def build_bitext(
    repo_root: Path,
    version: int,
    *,
    guard: AccessGuard | None = None,
    code_version: str | None = None,
) -> dict[str, object]:
    """Build `curated/bitext/v<version>` and freeze `bitext_test@<v>`, `bitext_unseen_test@<v>`.

    Returns counts only. Every check runs before the first protected write; a version that
    exists or is frozen is refused.
    """
    repo_root = repo_root.resolve()
    bitext = load_yaml_config(repo_root / BITEXT_CONFIG, BitextConfig)
    leakage = load_yaml_config(repo_root / LEAKAGE_CONFIG, LeakageConfig)
    if leakage.preprocessing_version != PREPROCESSING_VERSION:
        raise ValueError(
            f"{LEAKAGE_CONFIG} was fixed for preprocessing v{leakage.preprocessing_version}, but "
            f"this code is v{PREPROCESSING_VERSION}"
        )
    code_version = code_version or git_code_version(repo_root)
    if guard is None:
        access = load_yaml_config(repo_root / DATA_ACCESS_CONFIG, DataAccessConfig)
        guard = AccessGuard(access, repo_root=repo_root, code_version=code_version)

    out_dir = repo_root / "data" / CURATED / f"v{version}"
    if out_dir.exists():
        raise FileExistsError(f"{CURATED}/v{version} exists; dataset versions are immutable")
    test_identity = DatasetIdentity(name=TEST_DATASET, version=version)
    unseen_identity = DatasetIdentity(name=UNSEEN_DATASET, version=version)
    for identity in (test_identity, unseen_identity):
        if guard.frozen_record(identity) is not None:
            raise FileExistsError(f"{identity.key} is already frozen")
    configs = {path: sha256_file(repo_root / path) for path in (BITEXT_CONFIG, LEAKAGE_CONFIG)}
    reason = f"B3 Bitext build of {CURATED}/v{version}"

    with guard.build(test_identity, reason) as session:
        data = session.read_raw(bitext.source)
        source_sha = hashlib.sha256(data).hexdigest()
        records = curate(parse_bitext(data))
        near = leakage.bitext_near_duplicate
        clusters = leader_clusters(
            ((r.id, word_set(r.text)) for r in records),
            threshold=near.threshold,
            order_salt=near.order_salt,
        )
        splits = assign_splits(records, clusters, bitext)
        check = check_leakage(
            (LeakageRow(r.id, r.id, splits[r.id], (clusters[r.id],)) for r in records),
            PROTECTED_SPLITS,
        )
        excluded = {e.candidate_id for e in check.excluded}
        by_split: dict[str, list[BitextRecord]] = {split: [] for split in SPLITS}
        for r in records:
            if r.id not in excluded:
                by_split[splits[r.id]].append(r)
        provenance = SealedIndexProvenance(
            fingerprint_method=FINGERPRINT_METHOD,
            preprocessing_version=PREPROCESSING_VERSION,
            sources={bitext.source: source_sha},
            configs=configs,
        )

        session.write("test.parquet", _parquet(by_split["test"], clusters, "test"))
        for split in ("train", "dev"):
            session.release(
                f"data/{CURATED}/v{version}/{split}.parquet",
                _parquet(by_split[split], clusters, split),
                members=[r.id for r in by_split[split]],
            )
        seal_fingerprint_index(
            guard,
            session,
            protected_fingerprints(by_split["test"], leakage),
            provenance,
            extra_provenance={"dataset": f"{CURATED}/v{version}", "split": "test"},
        )

    with guard.build(unseen_identity, reason) as session:
        if hashlib.sha256(session.read_raw(bitext.source)).hexdigest() != source_sha:
            raise RuntimeError(f"{bitext.source} changed during the build")
        unseen_rows = _parquet(by_split["unseen_test"], clusters, "unseen_test")
        session.write("unseen_test.parquet", unseen_rows)
        seal_fingerprint_index(
            guard,
            session,
            protected_fingerprints(by_split["unseen_test"], leakage),
            provenance,
            extra_provenance={"dataset": f"{CURATED}/v{version}", "split": "unseen_test"},
        )

    row_counts = {split: len(by_split[split]) for split in SPLITS}
    cluster_counts = {split: len({clusters[r.id] for r in by_split[split]}) for split in SPLITS}
    released = by_split["train"] + by_split["dev"]
    write_manifest(
        out_dir,
        dataset=CURATED,
        version=version,
        inputs={bitext.source: source_sha},
        configs=configs,
        code_version=code_version,
        row_counts=row_counts,
        leakage_check=check,
        extra_counts={
            "clusters": cluster_counts,
            "category_train_dev": dict(sorted(Counter(r.category for r in released).items())),
        },
        provenance={
            "preprocessing_version": str(PREPROCESSING_VERSION),
            "protected_test": test_identity.key,
            "protected_unseen_test": unseen_identity.key,
        },
    )
    return {
        "dataset": f"{CURATED}/v{version}",
        "protected": [test_identity.key, unseen_identity.key],
        "row_counts": row_counts,
        "clusters": cluster_counts,
        "excluded": len(excluded),
        "largest_cluster_items": check.largest_cluster_items,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset-version", type=int, required=True)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    summary = build_bitext(args.repo_root, args.dataset_version)
    json.dump(summary, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
