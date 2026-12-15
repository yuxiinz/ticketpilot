"""Contracts of the B0 access guard (docs/data.md §5, docs/interfaces.md §2, §3).

The guard itself lives in `ticketpilot.eval.access`. These models describe its config, the
dataset identities it protects, its append-only records, and the only results that may leave
a leakage audit.
"""

import re
from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
DatasetName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
_IDENTITY = re.compile(r"^(?P<name>[a-z][a-z0-9_]*)@(?P<version>[1-9][0-9]*)$")


def _relative_path(value: str) -> str:
    """A non-empty POSIX path relative to the repository root, without `..` parts."""
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value:
        raise ValueError(f"expected a relative path without '..', got {value!r}")
    return value


RelativePath = Annotated[str, AfterValidator(_relative_path)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DatasetIdentity(_Model):
    """A protected dataset version, written `<name>@<version>` (e.g. `twitter_test@1`)."""

    name: DatasetName
    version: int = Field(ge=1)

    @property
    def key(self) -> str:
        return f"{self.name}@{self.version}"

    @classmethod
    def parse(cls, text: str) -> "DatasetIdentity":
        match = _IDENTITY.match(text)
        if match is None:
            raise ValueError(f"expected '<name>@<version>', got {text!r}")
        return cls(name=match["name"], version=int(match["version"]))


class ProtectedDataset(_Model):
    name: DatasetName
    root: RelativePath  # versions live in <root>/v<version>/


class DataAccessConfig(_Model):
    """`configs/data_access.yaml`. Audit mode has no frozen-file read permission by design."""

    version: int = Field(ge=1)
    protected_datasets: list[ProtectedDataset] = Field(min_length=1)
    raw_sources: list[RelativePath]
    sealed_index_root: RelativePath
    access_ledger: RelativePath
    freeze_registry: RelativePath
    test_read_ledger: RelativePath
    milestones: list[Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]*$")]] = Field(
        min_length=1
    )

    @model_validator(mode="after")
    def _names_are_unique(self) -> Self:
        names = [dataset.name for dataset in self.protected_datasets]
        if len(set(names)) != len(names):
            raise ValueError("protected dataset names must be unique")
        if len(set(self.milestones)) != len(self.milestones):
            raise ValueError("milestone names must be unique")
        return self

    def dataset(self, name: str) -> ProtectedDataset | None:
        return next((d for d in self.protected_datasets if d.name == name), None)


class LeakageIndexManifest(_Model):
    """The sealed, label-free index of one frozen dataset (interfaces.md §3)."""

    identity: str
    membership_count: int = Field(ge=0)
    membership_digest: Sha256  # SHA-256 over the sorted member IDs
    index_sha256: Sha256  # checksum of the sealed index file
    code_version: str
    config_sha256: Sha256  # hash of configs/data_access.yaml as loaded
    encoder_revision: str | None = None  # audit embeddings arrive with C1


class FreezeRecord(_Model):
    """One line of the append-only freeze registry."""

    identity: str
    frozen_at: datetime
    reason: str
    files: dict[str, Sha256]  # path inside the dataset version directory → SHA-256
    manifest_sha256: Sha256
    index: LeakageIndexManifest


AccessOperation = Literal[
    "develop_read",
    "build_start",
    "build_read_raw",
    "build_write",
    "build_release",
    "freeze",
    "audit_check",
    "report_start",
    "report_read",
    "report_end",
]


AccessOutcome = Literal["allowed", "denied", "ok", "failed"]


class AccessEvent(_Model):
    """One line of the append-only access ledger under `data/audit/`. Never holds content."""

    at: datetime
    operation: AccessOperation
    outcome: AccessOutcome
    identity: str | None = None
    detail: str = ""


class CandidateExclusion(_Model):
    candidate_id: str  # the caller's own candidate ID, never a protected ID it did not send
    # thread_id / duplicate_fingerprint: audit against sealed indexes (B0);
    # duplicate_cluster: shares a near-duplicate cluster with a protected pool (B1 checker).
    reason: Literal["thread_id", "duplicate_fingerprint", "duplicate_cluster"]


class LeakageAuditResult(_Model):
    """Everything a leakage audit may return: no test text, labels, vectors or matched IDs."""

    index_identities: list[str]
    index_sha256: list[Sha256]
    candidates_checked: int = Field(ge=0)
    excluded: list[CandidateExclusion]
    counts: dict[str, int]
