"""Contracts of the shared ETL layer (B1; docs/data.md §5, §7, docs/interfaces.md §3).

`DatasetManifest` is the `_manifest.json` of an ordinary (non-protected) dataset version.
`LeakageCheckResult` is the outcome of the thread-ID and near-duplicate-cluster check; it names
only excluded candidate items, never protected ones. `SealedIndexProvenance` is what every
sealed fingerprint index records about how its fingerprints were made. Protected datasets get
their manifest from the B0 guard's `freeze` (`ticketpilot.eval.access`).
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ticketpilot.contracts.access import CandidateExclusion, RelativePath, Sha256

MANIFEST_FILE = "_manifest.json"

# A sealed index holds identifiers and digests only: no text, labels or vectors (data.md §5).
MEMBER_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
FINGERPRINT_PATTERN = r"^[a-z0-9][a-z0-9_.-]*:[0-9a-f]{16,64}$"
MemberId = Annotated[str, StringConstraints(pattern=MEMBER_ID_PATTERN)]
Fingerprint = Annotated[str, StringConstraints(pattern=FINGERPRINT_PATTERN)]

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Count = Annotated[int, Field(ge=0)]
# `<zone>/<name>`, as in `curated/bitext/v3` (interfaces.md §5); the version is a separate field.
DatasetName = Annotated[
    str, StringConstraints(pattern=r"^(curated|labeled|features)/[a-z][a-z0-9_]*$")
]
MethodName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_.-]*$")]

_SOURCE_PREFIX = "source:"
_CONFIG_PREFIX = "config:"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LeakageCheckResult(_Model):
    """Thread-ID and near-duplicate-cluster check over one assignment (architecture.md §6).

    Non-protected items that share a cluster with a protected pool are excluded (whole threads);
    any thread in two pools, or cluster still spanning two pools afterwards, is a conflict.
    """

    protected_pools: list[NonBlank] = Field(min_length=1)
    items_checked: Count
    threads_checked: Count
    clusters_checked: Count
    largest_cluster_items: Count
    thread_conflicts: Count  # threads assigned to more than one pool
    cluster_conflicts: Count  # clusters spanning more than one pool after exclusions
    excluded: list[CandidateExclusion]  # candidate-side (non-protected) items only

    @property
    def passed(self) -> bool:
        return self.thread_conflicts == 0 and self.cluster_conflicts == 0

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [exclusion.candidate_id for exclusion in self.excluded]
        if len(set(ids)) != len(ids):
            raise ValueError("an item is excluded at most once")
        if len(ids) > self.items_checked or self.threads_checked > self.items_checked:
            raise ValueError("more excluded items or threads than items checked")
        if self.largest_cluster_items > self.items_checked:
            raise ValueError("a cluster cannot hold more items than were checked")
        if self.thread_conflicts > self.threads_checked:
            raise ValueError("more thread conflicts than threads checked")
        if self.cluster_conflicts > self.clusters_checked:
            raise ValueError("more cluster conflicts than clusters checked")
        return self


class DatasetManifest(_Model):
    """`_manifest.json` of `data/<zone>/<name>/v<N>/` (data.md §7)."""

    dataset: DatasetName
    version: int = Field(ge=1)
    created_at: datetime
    code_version: NonBlank  # git SHA, `-dirty` if the worktree had changes
    inputs: dict[RelativePath, Sha256] = Field(min_length=1)
    configs: dict[RelativePath, Sha256] = Field(min_length=1)
    files: dict[RelativePath, Sha256] = Field(min_length=1)  # output files, manifest excluded
    row_counts: dict[NonBlank, Count] = Field(min_length=1)  # per pool or split, after exclusions
    extra_counts: dict[NonBlank, dict[NonBlank, Count]] = Field(default_factory=dict)
    leakage_check: LeakageCheckResult
    provenance: dict[NonBlank, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if MANIFEST_FILE in self.files:
            raise ValueError(f"{MANIFEST_FILE} does not list itself")
        if not self.leakage_check.passed:
            raise ValueError("a dataset with a failed leakage check gets no manifest")
        kept = self.leakage_check.items_checked - len(self.leakage_check.excluded)
        if sum(self.row_counts.values()) != kept:
            raise ValueError(
                f"row counts sum to {sum(self.row_counts.values())}, but the leakage check kept "
                f"{kept} items"
            )
        return self


class SealedIndexProvenance(_Model):
    """How the fingerprints of a sealed index were made (interfaces.md §3).

    Stored as flat string entries in the frozen dataset's `_manifest.json` provenance.
    """

    fingerprint_method: MethodName  # e.g. minhash_lsh; parameters live in the hashed configs
    preprocessing_version: int = Field(ge=1)  # ticketpilot.text.PREPROCESSING_VERSION
    sources: dict[RelativePath, Sha256] = Field(min_length=1)
    configs: dict[RelativePath, Sha256] = Field(min_length=1)  # pools/split and leakage configs

    def as_provenance(self) -> dict[str, str]:
        flat = {
            "fingerprint_method": self.fingerprint_method,
            "preprocessing_version": str(self.preprocessing_version),
        }
        flat.update({f"{_SOURCE_PREFIX}{path}": digest for path, digest in self.sources.items()})
        flat.update({f"{_CONFIG_PREFIX}{path}": digest for path, digest in self.configs.items()})
        return flat

    @classmethod
    def from_provenance(cls, flat: Mapping[str, str]) -> "SealedIndexProvenance":
        """Read the entries written by `as_provenance`; other provenance keys are ignored."""
        return cls(
            fingerprint_method=flat["fingerprint_method"],
            preprocessing_version=int(flat["preprocessing_version"]),
            sources={
                key.removeprefix(_SOURCE_PREFIX): value
                for key, value in flat.items()
                if key.startswith(_SOURCE_PREFIX)
            },
            configs={
                key.removeprefix(_CONFIG_PREFIX): value
                for key, value in flat.items()
                if key.startswith(_CONFIG_PREFIX)
            },
        )

    @classmethod
    def reserved(cls, key: str) -> bool:
        """Whether a provenance key belongs to this record."""
        return key in {"fingerprint_method", "preprocessing_version"} or key.startswith(
            (_SOURCE_PREFIX, _CONFIG_PREFIX)
        )
