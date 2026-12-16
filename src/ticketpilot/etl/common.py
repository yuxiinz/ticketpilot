"""Shared ETL pieces (B1): Spark session, leakage checker, dataset manifests, sealed indexes.

- `spark_session`: a local PySpark session in UTC, bound to loopback.
- `check_leakage` / `check_leakage_frame`: thread-ID and near-duplicate-cluster check of one
  assignment (docs/architecture.md §6, docs/data.md §5). Non-protected threads that share a
  cluster with a protected pool are excluded; any remaining conflict raises `LeakageViolation`,
  which fails the job. Results name excluded candidate items only, never protected ones.
- `exact_fingerprint` / `minhash_fingerprints`: label-free duplicate fingerprints for sealed
  indexes and audits (`configs/leakage.yaml`).
- `write_manifest`: `_manifest.json` of an ordinary dataset version (data.md §7). Protected
  datasets get theirs from the B0 guard's `freeze`.
- `seal_fingerprint_index`: freezes a protected dataset through a B0 build session with a
  label-free member → fingerprint index and its provenance, then verifies the seal by audit.
"""

import hashlib
import json
import os
import random
import re
import subprocess
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import TypeAdapter, ValidationError

from ticketpilot.contracts.access import CandidateExclusion, FreezeRecord
from ticketpilot.contracts.configs import MinHashLsh
from ticketpilot.contracts.datasets import (
    MANIFEST_FILE,
    DatasetManifest,
    Fingerprint,
    LeakageCheckResult,
    MemberId,
    SealedIndexProvenance,
)
from ticketpilot.eval.access import AccessGuard, BuildSession, StaleArtifactError
from ticketpilot.text import PREPROCESSING_VERSION

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession

# --- Spark --------------------------------------------------------------------------------------

_LOCAL_MASTER = re.compile(r"^local(\[(\*|[1-9][0-9]*)\])?$")
# Fixed for correctness: timestamps (later-period cut) in UTC; local mode never leaves loopback.
_FIXED_CONF = {
    "spark.sql.session.timeZone": "UTC",
    "spark.driver.host": "127.0.0.1",
    "spark.driver.bindAddress": "127.0.0.1",
}
_DEFAULT_CONF = {"spark.ui.enabled": "false"}


def spark_session(
    app_name: str = "ticketpilot-etl",
    *,
    master: str = "local[*]",
    conf: Mapping[str, str] | None = None,
) -> "SparkSession":
    """Get or create the local Spark session (PySpark 3.5 needs a Java 17 runtime)."""
    if not _LOCAL_MASTER.match(master):
        raise ValueError(f"Spark runs in local mode only (local, local[N], local[*]), not {master}")
    settings = {**_DEFAULT_CONF, **(conf or {})}
    for key, value in _FIXED_CONF.items():
        if settings.get(key, value) != value:
            raise ValueError(f"{key} is fixed to {value}")
    settings.update(_FIXED_CONF)

    from pyspark.sql import SparkSession

    builder = SparkSession.builder.master(master).appName(app_name)
    for key, value in sorted(settings.items()):
        builder = builder.config(key, value)
    return builder.getOrCreate()


# --- hashes and code version --------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_code_version(repo_root: Path) -> str:
    """The checked-out git SHA, with `-dirty` if the worktree has uncommitted changes."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=repo_root, check=True, capture_output=True, text=True
        ).stdout.strip()

    sha = git("rev-parse", "HEAD")
    return f"{sha}-dirty" if git("status", "--porcelain") else sha


# --- leakage checker ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LeakageRow:
    """One assigned item: a thread, a thread prefix or a Bitext message (thread = its own ID)."""

    item_id: str
    thread_id: str
    pool: str
    clusters: tuple[str, ...] = ()  # near-duplicate cluster IDs of the item


class LeakageViolation(RuntimeError):
    """A thread or near-duplicate cluster spans pools. The job must fail."""

    def __init__(self, result: LeakageCheckResult) -> None:
        self.result = result
        super().__init__(
            f"leakage check failed: {result.thread_conflicts} thread(s) in more than one pool, "
            f"{result.cluster_conflicts} near-duplicate cluster(s) spanning pools after "
            f"excluding {len(result.excluded)} candidate item(s)"
        )


def check_leakage(
    rows: Iterable[LeakageRow], protected_pools: Collection[str]
) -> LeakageCheckResult:
    """Check one assignment by thread ID and near-duplicate cluster.

    Every non-protected thread with an item in a cluster that also holds a protected item leaves
    its pool (the whole cluster leaves the other pools; protected membership never changes).
    A thread in two pools, or a cluster that still spans two pools, raises `LeakageViolation`.
    """
    protected = frozenset(protected_pools)
    if not protected:
        raise ValueError("name at least one protected pool (e.g. test)")
    items: dict[str, LeakageRow] = {}
    thread_pools: dict[str, set[str]] = defaultdict(set)
    cluster_items: dict[str, set[str]] = defaultdict(set)
    for item in rows:
        if item.item_id in items:
            raise ValueError("duplicate item ID in the leakage-check input")
        items[item.item_id] = item
        thread_pools[item.thread_id].add(item.pool)
        for cluster in item.clusters:
            cluster_items[cluster].add(item.item_id)

    excluded_threads = {
        items[member].thread_id
        for members in cluster_items.values()
        if any(items[member].pool in protected for member in members)
        for member in members
        if items[member].pool not in protected
    }
    excluded = sorted(
        item_id
        for item_id, item in items.items()
        if item.pool not in protected and item.thread_id in excluded_threads
    )
    excluded_set = set(excluded)
    cluster_conflicts = sum(
        1
        for members in cluster_items.values()
        if len({items[m].pool for m in members if m not in excluded_set}) > 1
    )
    result = LeakageCheckResult(
        protected_pools=sorted(protected),
        items_checked=len(items),
        threads_checked=len(thread_pools),
        clusters_checked=len(cluster_items),
        largest_cluster_items=max((len(m) for m in cluster_items.values()), default=0),
        thread_conflicts=sum(1 for pools in thread_pools.values() if len(pools) > 1),
        cluster_conflicts=cluster_conflicts,
        excluded=[CandidateExclusion(candidate_id=i, reason="duplicate_cluster") for i in excluded],
    )
    if not result.passed:
        raise LeakageViolation(result)
    return result


def _clusters(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Iterable):
        return tuple(str(cluster) for cluster in value if cluster is not None)
    raise TypeError(f"clusters must be a string or an array, got {type(value).__name__}")


def leakage_rows(
    frame: "DataFrame",
    *,
    item_col: str = "item_id",
    thread_col: str = "thread_id",
    pool_col: str = "pool",
    clusters_col: str | None = "dup_clusters",
) -> Iterator[LeakageRow]:
    """Stream the checker's columns of a Spark DataFrame (array or single-string clusters)."""
    columns = [item_col, thread_col, pool_col] + ([clusters_col] if clusters_col else [])
    for record in frame.select(*columns).toLocalIterator():
        clusters = _clusters(record[3]) if clusters_col else ()
        yield LeakageRow(str(record[0]), str(record[1]), str(record[2]), clusters)


def check_leakage_frame(
    frame: "DataFrame",
    protected_pools: Collection[str],
    *,
    item_col: str = "item_id",
    thread_col: str = "thread_id",
    pool_col: str = "pool",
    clusters_col: str | None = "dup_clusters",
) -> LeakageCheckResult:
    """`check_leakage` over a Spark DataFrame; the rule itself is implemented once."""
    rows = leakage_rows(
        frame,
        item_col=item_col,
        thread_col=thread_col,
        pool_col=pool_col,
        clusters_col=clusters_col,
    )
    return check_leakage(rows, protected_pools)


# --- duplicate fingerprints ---------------------------------------------------------------------

_MERSENNE_61 = (1 << 61) - 1


@lru_cache(maxsize=8)
def _permutations(num_perm: int, seed: int) -> tuple[tuple[int, int], ...]:
    rng = random.Random(seed)
    return tuple(
        (rng.randrange(1, _MERSENNE_61), rng.randrange(0, _MERSENNE_61)) for _ in range(num_perm)
    )


def _token_hash(token: str) -> int:
    return int.from_bytes(hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest(), "big")


def exact_fingerprint(text: str) -> str:
    """`exact_sha256:<hex>` of normalized text: equal only for identical normalized texts."""
    return f"exact_sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def minhash_fingerprints(tokens: Collection[str], config: MinHashLsh) -> list[str]:
    """One `minhash_lsh.bNN:<hex>` fingerprint per LSH band; none for an empty token set.

    Two sets share a band with probability 1 - (1 - J^rows)^bands for Jaccard J, so a band match
    approximates the near-duplicate threshold and errs towards excluding more candidates.
    """
    if not tokens:
        return []
    hashes = [_token_hash(token) for token in tokens]
    signature = [
        min((a * value + b) % _MERSENNE_61 for value in hashes)
        for a, b in _permutations(config.num_perm, config.seed)
    ]
    rows = config.rows
    prints = []
    for band in range(config.bands):
        values = signature[band * rows : (band + 1) * rows]
        digest = hashlib.blake2b(
            b"".join(v.to_bytes(8, "big") for v in values), digest_size=8
        ).hexdigest()
        prints.append(f"{config.method}.b{band:02d}:{digest}")
    return prints


# --- dataset manifests --------------------------------------------------------------------------


def manifest_bytes(manifest: DatasetManifest) -> bytes:
    return json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True).encode() + b"\n"


def _output_files(directory: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"{path} is a symlink; dataset outputs must be regular files")
        if path.is_file() and not path.name.startswith((MANIFEST_FILE, f".{MANIFEST_FILE}")):
            files[path.relative_to(directory).as_posix()] = sha256_file(path)
    return files


def write_manifest(
    directory: Path,
    *,
    dataset: str,
    version: int,
    inputs: Mapping[str, str],
    configs: Mapping[str, str],
    code_version: str,
    row_counts: Mapping[str, int],
    leakage_check: LeakageCheckResult,
    extra_counts: Mapping[str, Mapping[str, int]] | None = None,
    provenance: Mapping[str, str] | None = None,
    created_at: datetime | None = None,
) -> DatasetManifest:
    """Hash the outputs of `data/<dataset>/v<version>/` and write its `_manifest.json` once.

    Refuses a failed leakage check, row counts that disagree with it, and an existing manifest.
    """
    expected = f"{dataset}/v{version}"
    if not directory.as_posix().endswith(f"/{expected}"):
        raise ValueError(f"{directory} is not a {expected} directory")
    target = directory / MANIFEST_FILE
    if target.exists():
        raise FileExistsError(f"{target} exists; dataset versions are immutable")
    files = _output_files(directory)
    if not files:
        raise ValueError(f"{directory} has no output files")
    manifest = DatasetManifest(
        dataset=dataset,
        version=version,
        created_at=created_at or datetime.now(UTC),
        code_version=code_version,
        inputs=dict(inputs),
        configs=dict(configs),
        files=files,
        row_counts=dict(row_counts),
        extra_counts={key: dict(value) for key, value in (extra_counts or {}).items()},
        leakage_check=leakage_check,
        provenance=dict(provenance or {}),
    )
    temporary = directory / f".{MANIFEST_FILE}.tmp"
    temporary.write_bytes(manifest_bytes(manifest))
    try:
        os.link(temporary, target)  # fails if a manifest appeared meanwhile
    finally:
        temporary.unlink()
    return manifest


# --- sealed fingerprint index -------------------------------------------------------------------

_SEALED_MEMBERS: TypeAdapter[dict[str, list[str]]] = TypeAdapter(dict[MemberId, list[Fingerprint]])


def seal_fingerprint_index(
    guard: AccessGuard,
    session: BuildSession,
    members: Mapping[str, Sequence[str]],
    provenance: SealedIndexProvenance,
    *,
    extra_provenance: Mapping[str, str] | None = None,
) -> FreezeRecord:
    """Freeze the session's dataset with a label-free index: member ID → fingerprints.

    Members are thread or item IDs; fingerprints are method-prefixed hex digests, so no text,
    label or vector can enter the index. After the freeze the index is re-verified through an
    audit (checksum and membership digest), which fails closed.
    """
    try:
        sealed = _SEALED_MEMBERS.validate_python(
            {key: list(value) for key, value in members.items()}
        )
    except ValidationError as error:
        # The pydantic message would echo the offending values; they may be protected text.
        raise ValueError(
            f"{error.error_count()} sealed-index entries are not IDs mapped to "
            "method-prefixed hex digests"
        ) from None
    if not sealed:
        raise ValueError("a sealed index needs at least one member")
    if provenance.preprocessing_version != PREPROCESSING_VERSION:
        raise ValueError(
            f"fingerprints from preprocessing v{provenance.preprocessing_version}, but this code "
            f"is v{PREPROCESSING_VERSION}"
        )
    extra = dict(extra_provenance or {})
    reserved = sorted(key for key in extra if SealedIndexProvenance.reserved(key))
    if reserved:
        raise ValueError(f"provenance keys {reserved} are reserved for the index provenance")

    identity = session.identity
    session.freeze(sealed, {**provenance.as_provenance(), **extra})
    record = guard.frozen_record(identity)
    if record is None or record.index.membership_count != len(sealed):
        raise StaleArtifactError(f"freeze record of {identity.key} does not match its index")
    with guard.audit(f"B1 seal verification of {identity.key}") as audit:
        result = audit.check({})
    if (identity.key, record.index.index_sha256) not in zip(
        result.index_identities, result.index_sha256, strict=True
    ):
        raise StaleArtifactError(f"sealed index of {identity.key} is not visible to audits")
    return record
