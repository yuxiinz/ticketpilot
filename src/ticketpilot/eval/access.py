"""B0 access guard: the only code path to protected test data (docs/data.md §5).

Three modes, each a context manager on `AccessGuard`:

- `build(identity)`: before freeze, reads raw sources, writes one protected dataset version,
  releases non-test outputs only if they contain no frozen member, and finally freezes it.
- `audit()`: checks candidate IDs and fingerprints against the sealed, label-free indexes.
  It returns only candidate-side exclusions and counts, and has no way to open frozen files.
- `report(milestone, identity, models)`: reads a frozen dataset for a permitted milestone.
  The test-read ledger row is written before any file is opened and is kept on failure.

Ordinary code reads through `open_development`, which denies protected paths, symlinks into
them and byte-identical copies of frozen files. Every guard operation appends to the access
ledger; denials are logged too. Missing or changed artifacts fail closed.
"""

import hashlib
import json
import os
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from uuid import uuid4

from ticketpilot.contracts.access import (
    AccessEvent,
    AccessOperation,
    AccessOutcome,
    CandidateExclusion,
    DataAccessConfig,
    DatasetIdentity,
    FreezeRecord,
    LeakageAuditResult,
    LeakageIndexManifest,
)

MANIFEST_NAME = "_manifest.json"
INDEX_NAME = "index.json"
LEDGER_SECTION = "## Test-set reads"
PLACEHOLDER_ROW = "| — | — | — | — | — |"
_MODEL_NAME = re.compile(r"^[A-Za-z0-9_.:@/-]+$")
_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_READ_ONLY = 0o444


class AccessDenied(PermissionError):
    """The guard refused an operation. Nothing protected was returned."""


class StaleArtifactError(AccessDenied):
    """A frozen file or sealed index is missing or no longer matches its freeze record."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _safe_name(name: str) -> PurePosixPath:
    """A file name relative to a dataset version directory."""
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts or "\\" in name:
        raise AccessDenied(f"invalid dataset file name {name!r}")
    return path


class AccessGuard:
    def __init__(
        self,
        config: DataAccessConfig,
        repo_root: Path,
        clock: Callable[[], datetime] | None = None,
        code_version: str = "unknown",
    ) -> None:
        self._config = config
        self._root = repo_root.resolve()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._code_version = code_version
        self._config_sha256 = sha256_bytes(_canonical_json(config.model_dump(mode="json")))

    # --- paths and records ------------------------------------------------------------------

    def _path(self, relative: str) -> Path:
        return (self._root / relative).resolve()

    def _protected_roots(self) -> list[Path]:
        config = self._config
        relative = [d.root for d in config.protected_datasets] + list(config.raw_sources)
        relative += [config.sealed_index_root, config.access_ledger, config.freeze_registry]
        return [self._path(item) for item in relative]

    def _is_protected(self, path: Path) -> bool:
        resolved = path.resolve()
        return any(_is_within(resolved, root) for root in self._protected_roots())

    def _dataset_dir(self, identity: DatasetIdentity) -> Path:
        spec = self._config.dataset(identity.name)
        if spec is None:
            raise AccessDenied(f"{identity.key} is not a protected dataset in data_access.yaml")
        return self._path(spec.root) / f"v{identity.version}"

    def _index_path(self, identity_key: str) -> Path:
        return self._path(self._config.sealed_index_root) / identity_key / INDEX_NAME

    def _log(
        self,
        operation: AccessOperation,
        outcome: AccessOutcome,
        identity: DatasetIdentity | None = None,
        detail: str = "",
    ) -> None:
        event = AccessEvent(
            at=self._clock(),
            operation=operation,
            outcome=outcome,
            identity=identity.key if identity else None,
            detail=detail,
        )
        _append_line(self._path(self._config.access_ledger), event.model_dump_json())

    def _deny(
        self,
        operation: AccessOperation,
        message: str,
        identity: DatasetIdentity | None = None,
        error: type[AccessDenied] = AccessDenied,
    ) -> AccessDenied:
        self._log(operation, "denied", identity, message)
        return error(message)

    def frozen_records(self) -> dict[str, FreezeRecord]:
        path = self._path(self._config.freeze_registry)
        if not path.exists():
            return {}
        records: dict[str, FreezeRecord] = {}
        for line in path.read_text().splitlines():
            record = FreezeRecord.model_validate_json(line)
            if record.identity in records:
                raise StaleArtifactError(f"freeze registry lists {record.identity} twice")
            records[record.identity] = record
        return records

    def frozen_record(self, identity: DatasetIdentity) -> FreezeRecord | None:
        return self.frozen_records().get(identity.key)

    def _sealed_members(self, record: FreezeRecord) -> dict[str, list[str]]:
        """Load and verify one sealed index; never rebuilt from frozen files or raw copies."""
        path = self._index_path(record.identity)
        if not path.is_file():
            raise StaleArtifactError(f"sealed index of {record.identity} is missing")
        data = path.read_bytes()
        if sha256_bytes(data) != record.index.index_sha256:
            raise StaleArtifactError(f"sealed index of {record.identity} does not match its freeze")
        members: dict[str, list[str]] = json.loads(data)["members"]
        if _membership_digest(members) != record.index.membership_digest:
            raise StaleArtifactError(f"sealed membership of {record.identity} does not match")
        return members

    # --- development reads ------------------------------------------------------------------

    def open_development(self, path: Path) -> bytes:
        """Read an ordinary (train/dev/curated) file; protected material is refused."""
        if self._is_protected(path):
            raise self._deny("develop_read", f"{path} is protected; use the B0 guard modes")
        data = path.read_bytes()
        frozen_hashes = {
            digest
            for record in self.frozen_records().values()
            for digest in record.files.values()
            if digest != _EMPTY_SHA256
        }
        if sha256_bytes(data) in frozen_hashes:
            raise self._deny("develop_read", f"{path} is a copy of a frozen file")
        return data

    # --- build and freeze -------------------------------------------------------------------

    @contextmanager
    def build(self, identity: DatasetIdentity, reason: str) -> Iterator["BuildSession"]:
        if self._config.dataset(identity.name) is None:
            raise self._deny("build_start", f"{identity.key} is not a protected dataset", identity)
        if self.frozen_record(identity) is not None:
            raise self._deny("build_start", f"{identity.key} is already frozen", identity)
        self._log("build_start", "allowed", identity, reason)
        session = BuildSession(self, identity, reason)
        try:
            yield session
        finally:
            session._closed = True

    # --- leakage audit ----------------------------------------------------------------------

    @contextmanager
    def audit(self, reason: str) -> Iterator["AuditSession"]:
        yield AuditSession(self, reason)

    # --- milestone report -------------------------------------------------------------------

    @contextmanager
    def report(
        self, milestone: str, identity: DatasetIdentity, models: Sequence[str]
    ) -> Iterator["ReportSession"]:
        if milestone not in self._config.milestones:
            raise self._deny("report_start", f"milestone {milestone!r} is not permitted", identity)
        if not models or not all(_MODEL_NAME.match(model) for model in models):
            raise self._deny("report_start", "declare the evaluated models by name", identity)
        record = self.frozen_record(identity)
        if record is None:
            raise self._deny("report_start", f"{identity.key} is not frozen", identity)
        ledger = TestReadLedger(self._path(self._config.test_read_ledger))
        try:
            ledger.check_table()
        except ValueError as error:
            raise self._deny("report_start", str(error), identity) from None
        if ledger.has_completed_read(milestone, identity):
            message = f"{milestone} has already read {identity.key}"
            raise self._deny("report_start", message, identity)

        read_id = uuid4().hex[:8]
        row = (
            f"| {self._clock().date().isoformat()} | {milestone} "
            f"| {identity.key} (sha256:{record.manifest_sha256[:12]}) "
            f"| {', '.join(models)} | started (read {read_id}) |"
        )
        ledger.append(row)  # before any frozen file is opened
        self._log("report_start", "allowed", identity, f"{milestone} read {read_id}")
        session = ReportSession(self, identity, record)
        try:
            yield session
        except BaseException as error:
            status = f"failed: {type(error).__name__}"
            ledger.complete(read_id, status)
            self._log("report_end", "failed", identity, f"read {read_id}: {status}")
            raise
        else:
            ledger.complete(read_id, "ok")
            self._log("report_end", "ok", identity, f"read {read_id}")
        finally:
            session._closed = True


class BuildSession:
    """Pre-freeze construction of one protected dataset version."""

    def __init__(self, guard: AccessGuard, identity: DatasetIdentity, reason: str) -> None:
        self._guard = guard
        self._identity = identity
        self._reason = reason
        self._dir = guard._dataset_dir(identity)
        self._closed = False

    @property
    def identity(self) -> DatasetIdentity:
        """The protected dataset version this session builds."""
        return self._identity

    def _check_open(self, operation: AccessOperation) -> None:
        if self._closed:
            raise self._guard._deny(operation, "build session is closed", self._identity)

    def read_raw(self, relative: str) -> bytes:
        """Read a raw source file. Other protected or ordinary files are not build inputs."""
        self._check_open("build_read_raw")
        path = self._guard._path(relative)
        raw_roots = [self._guard._path(source) for source in self._guard._config.raw_sources]
        if not any(_is_within(path, root) for root in raw_roots):
            message = f"{relative} is not a configured raw source"
            raise self._guard._deny("build_read_raw", message, self._identity)
        data = path.read_bytes()
        self._guard._log("build_read_raw", "allowed", self._identity, relative)
        return data

    def write(self, name: str, data: bytes) -> None:
        """Write a file of the dataset version under construction."""
        self._check_open("build_write")
        try:
            target = (self._dir / _safe_name(name)).resolve()
        except AccessDenied as error:
            raise self._guard._deny("build_write", str(error), self._identity) from None
        if name == MANIFEST_NAME or not _is_within(target, self._dir) or target == self._dir:
            raise self._guard._deny("build_write", f"cannot write {name!r}", self._identity)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        self._guard._log("build_write", "allowed", self._identity, name)

    def release(self, relative: str, data: bytes, members: Sequence[str]) -> None:
        """Write a non-test output (e.g. a train/dev partition) that holds no frozen member."""
        self._check_open("build_release")
        target = self._guard._path(relative)
        if self._guard._is_protected(target):
            raise self._guard._deny("build_release", f"{relative} is protected", self._identity)
        frozen_members: set[str] = set()
        for record in self._guard.frozen_records().values():
            frozen_members |= self._guard._sealed_members(record).keys()
        overlap = len(frozen_members.intersection(members))
        if overlap:
            message = f"{relative} would release {overlap} frozen member(s)"
            raise self._guard._deny("build_release", message, self._identity)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        self._guard._log("build_release", "allowed", self._identity, relative)

    def freeze(self, members: Mapping[str, Sequence[str]], provenance: Mapping[str, str]) -> None:
        """Seal the index, write the manifest, record the freeze and make files read-only."""
        self._check_open("freeze")
        guard, identity = self._guard, self._identity
        if guard.frozen_record(identity) is not None:
            raise guard._deny("freeze", f"{identity.key} is already frozen", identity)
        sealed = {member: sorted(set(prints)) for member, prints in members.items()}
        index_bytes = _canonical_json({"identity": identity.key, "members": sealed})
        index_path = guard._index_path(identity.key)
        index_path.parent.mkdir(parents=True, exist_ok=True)
        index_path.write_bytes(index_bytes)
        index = LeakageIndexManifest(
            identity=identity.key,
            membership_count=len(sealed),
            membership_digest=_membership_digest(sealed),
            index_sha256=sha256_bytes(index_bytes),
            code_version=guard._code_version,
            config_sha256=guard._config_sha256,
        )

        self._dir.mkdir(parents=True, exist_ok=True)
        files = _hash_tree(self._dir)
        manifest = {
            "identity": identity.key,
            "reason": self._reason,
            "provenance": dict(provenance),
            "files": files,
            "index": index.model_dump(mode="json"),
        }
        manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode() + b"\n"
        (self._dir / MANIFEST_NAME).write_bytes(manifest_bytes)
        record = FreezeRecord(
            identity=identity.key,
            frozen_at=guard._clock(),
            reason=self._reason,
            files={**files, MANIFEST_NAME: sha256_bytes(manifest_bytes)},
            manifest_sha256=sha256_bytes(manifest_bytes),
            index=index,
        )
        for path in [*self._dir.rglob("*"), index_path]:
            if path.is_file():
                path.chmod(_READ_ONLY)
        _append_line(guard._path(guard._config.freeze_registry), record.model_dump_json())
        guard._log("freeze", "ok", identity, f"{len(record.files)} files, {len(sealed)} members")
        self._closed = True


class AuditSession:
    """Index-only leakage audit. Its single method returns candidate-side results only."""

    def __init__(self, guard: AccessGuard, reason: str) -> None:
        self._guard = guard
        self._reason = reason

    def check(self, candidates: Mapping[str, Sequence[str]]) -> LeakageAuditResult:
        """Exclude candidates whose ID or any fingerprint occurs in a frozen dataset."""
        records = sorted(self._guard.frozen_records().values(), key=lambda r: r.identity)
        member_ids: set[str] = set()
        fingerprints: set[str] = set()
        for record in records:
            try:
                members = self._guard._sealed_members(record)
            except StaleArtifactError as error:
                self._guard._log("audit_check", "denied", None, str(error))
                raise
            member_ids |= members.keys()
            for prints in members.values():
                fingerprints.update(prints)

        excluded: list[CandidateExclusion] = []
        for candidate_id, prints in candidates.items():
            if candidate_id in member_ids:
                excluded.append(CandidateExclusion(candidate_id=candidate_id, reason="thread_id"))
            elif fingerprints.intersection(prints):
                excluded.append(
                    CandidateExclusion(candidate_id=candidate_id, reason="duplicate_fingerprint")
                )
        counts: dict[str, int] = {}
        for exclusion in excluded:
            counts[exclusion.reason] = counts.get(exclusion.reason, 0) + 1
        result = LeakageAuditResult(
            index_identities=[record.identity for record in records],
            index_sha256=[record.index.index_sha256 for record in records],
            candidates_checked=len(candidates),
            excluded=excluded,
            counts=counts,
        )
        detail = f"{self._reason}: {len(candidates)} checked, {len(excluded)} excluded"
        self._guard._log("audit_check", "ok", None, detail)
        return result


class ReportSession:
    """Reads files of one frozen dataset during a ledgered milestone report."""

    def __init__(self, guard: AccessGuard, identity: DatasetIdentity, record: FreezeRecord) -> None:
        self._guard = guard
        self._identity = identity
        self._record = record
        self._dir = guard._dataset_dir(identity)
        self._closed = False

    def open(self, name: str) -> bytes:
        guard, identity = self._guard, self._identity
        if self._closed:
            raise guard._deny("report_read", "report session is closed", identity)
        try:
            path = (self._dir / _safe_name(name)).resolve()
        except AccessDenied as error:
            raise guard._deny("report_read", str(error), identity) from None
        if name not in self._record.files or not _is_within(path, self._dir):
            raise guard._deny("report_read", f"{name!r} is not a frozen file", identity)
        if not path.is_file():
            raise guard._deny("report_read", f"{name} is missing", identity, StaleArtifactError)
        data = path.read_bytes()
        if sha256_bytes(data) != self._record.files[name]:
            message = f"{name} changed after freeze"
            raise guard._deny("report_read", message, identity, StaleArtifactError)
        guard._log("report_read", "allowed", identity, name)
        return data


class TestReadLedger:
    """The "Test-set reads" table in docs/roadmap.md. Rows are appended, never removed."""

    __test__ = False  # not a pytest class

    def __init__(self, path: Path) -> None:
        self._path = path

    def _section(self, text: str) -> tuple[int, int]:
        start = text.find(f"\n{LEDGER_SECTION}\n")
        if start < 0:
            raise ValueError(f"test-read ledger section missing in {self._path.name}")
        end = text.find("\n## ", start + 1)
        return start, len(text) if end < 0 else end

    def _table_lines(self, lines: list[str]) -> list[int]:
        return [i for i, line in enumerate(lines) if line.startswith("|")]

    def check_table(self) -> None:
        text = self._path.read_text() if self._path.exists() else ""
        start, end = self._section(text)
        if len(self._table_lines(text[start:end].split("\n"))) < 2:
            raise ValueError(f"test-read ledger table missing in {self._path.name}")

    def rows(self) -> list[str]:
        text = self._path.read_text()
        start, end = self._section(text)
        lines = text[start:end].split("\n")
        return [lines[i] for i in self._table_lines(lines)[2:]]

    def has_completed_read(self, milestone: str, identity: DatasetIdentity) -> bool:
        for row in self.rows():
            cells = [cell.strip() for cell in row.strip("|").split("|")]
            if (
                len(cells) == 5
                and cells[1] == milestone
                and cells[2].startswith(f"{identity.key} ")
                and cells[4].startswith("ok")
            ):
                return True
        return False

    def append(self, row: str) -> None:
        text = self._path.read_text()
        start, end = self._section(text)
        lines = text[start:end].split("\n")
        table = self._table_lines(lines)
        last = table[-1]
        if lines[last].strip() == PLACEHOLDER_ROW:
            lines[last] = row
        else:
            lines.insert(last + 1, row)
        self._write(text[:start] + "\n".join(lines) + text[end:])

    def complete(self, read_id: str, status: str) -> None:
        marker = f"started (read {read_id})"
        text = self._path.read_text()
        if text.count(marker) != 1:
            raise StaleArtifactError(f"test-read ledger entry {read_id} not found")
        self._write(text.replace(marker, f"{status} (read {read_id})"))

    def _write(self, text: str) -> None:
        temporary = self._path.with_name(f".{self._path.name}.tmp")
        temporary.write_text(text)
        os.replace(temporary, self._path)


def _membership_digest(members: Mapping[str, object]) -> str:
    return sha256_bytes(_canonical_json(sorted(members)))


def _hash_tree(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): sha256_bytes(path.read_bytes())
        for path in sorted(directory.rglob("*"))
        if path.is_file() and path.name != MANIFEST_NAME
    }


def _append_line(path: Path, line: str) -> None:
    """Append one JSON line and flush it to disk before returning."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())
