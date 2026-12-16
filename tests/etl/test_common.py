"""B1 shared ETL: leakage checker, dataset manifest writer and sealed fingerprint-index writer."""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from ticketpilot.contracts.access import DataAccessConfig, DatasetIdentity, FreezeRecord
from ticketpilot.contracts.datasets import (
    DatasetManifest,
    LeakageCheckResult,
    SealedIndexProvenance,
)
from ticketpilot.etl.common import (
    LeakageRow,
    LeakageViolation,
    check_leakage,
    git_code_version,
    manifest_bytes,
    seal_fingerprint_index,
    sha256_file,
    write_manifest,
)
from ticketpilot.eval.access import AccessGuard, StaleArtifactError
from ticketpilot.text import PREPROCESSING_VERSION

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
SHA = "a" * 64
TEST_THREADS = DatasetIdentity.parse("twitter_test_threads@1")
ROADMAP = """# Roadmap

## Test-set reads

| Date | Milestone | Test set (version, hash) | Models evaluated | Report |
|---|---|---|---|---|
| — | — | — | — | — |
"""


def fp(name: str) -> str:
    """A method-prefixed digest fingerprint, as B2's MinHash bands will produce."""
    return "minhash_lsh.b00:" + hashlib.sha256(name.encode()).hexdigest()[:16]


def row(item: str, pool: str, *clusters: str, thread: str | None = None) -> LeakageRow:
    return LeakageRow(item_id=item, thread_id=thread or item, pool=pool, clusters=clusters)


# --- leakage checker: thread ID + near-duplicate cluster --------------------------------------


def test_clean_assignment_passes() -> None:
    rows = [
        row("t1:2", "train", "c1", thread="t1"),
        row("t1:4", "train", "c1", "c2", thread="t1"),
        row("t2", "dev", "c3"),
        row("t3", "test", "c4"),
        row("t4", "simulation"),
    ]
    result = check_leakage(rows, protected_pools={"test"})
    assert result.passed
    assert result.items_checked == 5
    assert result.threads_checked == 4
    assert result.clusters_checked == 4
    assert result.largest_cluster_items == 2
    assert result.excluded == []
    assert result.protected_pools == ["test"]


def test_injected_thread_leak_fails_the_check() -> None:
    rows = [
        row("t1:2", "train", thread="t1"),
        row("t1:4", "test", thread="t1"),  # injected: one thread in two pools
        row("t2", "dev"),
    ]
    with pytest.raises(LeakageViolation) as raised:
        check_leakage(rows, protected_pools={"test"})
    result = raised.value.result
    assert result.thread_conflicts == 1
    assert not result.passed
    assert "t1" not in str(raised.value)  # counts only, never protected IDs


def test_injected_cluster_leak_between_ordinary_pools_fails_the_check() -> None:
    rows = [row("t1", "train", "c9"), row("t2", "dev", "c9"), row("t3", "test", "c1")]
    with pytest.raises(LeakageViolation) as raised:
        check_leakage(rows, protected_pools={"test"})
    assert raised.value.result.cluster_conflicts == 1
    assert raised.value.result.thread_conflicts == 0


def test_cluster_shared_with_test_excludes_the_whole_candidate_thread() -> None:
    rows = [
        row("t1:2", "train", "c1", thread="t1"),
        row("t1:4", "train", "c5", thread="t1"),
        row("t2", "dev", "c1"),
        row("t3", "test", "c1"),
        row("t4", "train", "c2"),
    ]
    result = check_leakage(rows, protected_pools={"test"})
    assert result.passed
    excluded = {(e.candidate_id, e.reason) for e in result.excluded}
    assert excluded == {
        ("t1:2", "duplicate_cluster"),
        ("t1:4", "duplicate_cluster"),
        ("t2", "duplicate_cluster"),
    }
    assert "t3" not in result.model_dump_json()  # candidate-side output only
    assert result.largest_cluster_items == 3


def test_excluding_a_thread_resolves_its_other_cluster_conflicts() -> None:
    rows = [
        row("t1", "train", "c1", "c2"),  # c1 touches test, so t1 leaves train
        row("t2", "dev", "c2"),
        row("t3", "test", "c1"),
    ]
    result = check_leakage(rows, protected_pools={"test"})
    assert result.passed
    assert [e.candidate_id for e in result.excluded] == ["t1"]


def test_conflicts_between_protected_pools_are_not_resolved() -> None:
    rows = [row("u1", "test", "c1"), row("u2", "unseen_test", "c1"), row("u3", "train", "c1")]
    with pytest.raises(LeakageViolation) as raised:
        check_leakage(rows, protected_pools={"test", "unseen_test"})
    assert raised.value.result.cluster_conflicts == 1
    assert [e.candidate_id for e in raised.value.result.excluded] == ["u3"]


def test_checker_rejects_ambiguous_input() -> None:
    with pytest.raises(ValueError, match="duplicate item"):
        check_leakage([row("t1", "train"), row("t1", "train")], protected_pools={"test"})
    with pytest.raises(ValueError, match="protected pool"):
        check_leakage([row("t1", "train")], protected_pools=set())


# --- dataset manifest writer ------------------------------------------------------------------


def _passed(items: int = 3) -> LeakageCheckResult:
    return check_leakage([row(f"t{i}", "train") for i in range(items)], protected_pools={"test"})


def _dataset_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "data/curated/twitter/v1"
    (directory / "threads").mkdir(parents=True)
    (directory / "threads/part-0.parquet").write_bytes(b"PAR1 rows PAR1")
    (directory / "threads/_SUCCESS").write_bytes(b"")
    return directory


def _write(directory: Path, **overrides: object) -> DatasetManifest:
    fields: dict[str, object] = {
        "dataset": "curated/twitter",
        "version": 1,
        "inputs": {"data/raw/twitter/twcs/twcs.csv": SHA},
        "configs": {"configs/pools.yaml": SHA},
        "code_version": "0123abc",
        "row_counts": {"train": 3},
        "leakage_check": _passed(),
        "created_at": NOW,
    }
    fields.update(overrides)
    return write_manifest(directory, **fields)  # type: ignore[arg-type]


def test_manifest_records_output_checksums_and_validates(tmp_path: Path) -> None:
    directory = _dataset_dir(tmp_path)
    manifest = _write(directory, extra_counts={"company": {"Tesco": 3}})
    assert manifest.files == {
        "threads/_SUCCESS": hashlib.sha256(b"").hexdigest(),
        "threads/part-0.parquet": hashlib.sha256(b"PAR1 rows PAR1").hexdigest(),
    }
    data = (directory / "_manifest.json").read_bytes()
    assert data == manifest_bytes(manifest)
    assert DatasetManifest.model_validate_json(data) == manifest


def test_manifest_refuses_a_failed_leakage_check(tmp_path: Path) -> None:
    directory = _dataset_dir(tmp_path)
    failed = LeakageCheckResult.model_validate(
        {**_passed().model_dump(), "cluster_conflicts": 1, "clusters_checked": 1}
    )
    with pytest.raises(ValidationError, match="failed leakage check"):
        _write(directory, leakage_check=failed)
    assert not (directory / "_manifest.json").exists()


def test_manifest_counts_must_match_the_checked_items(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="row counts"):
        _write(_dataset_dir(tmp_path), row_counts={"train": 2})


def test_manifest_is_written_once_per_version(tmp_path: Path) -> None:
    directory = _dataset_dir(tmp_path)
    _write(directory)
    with pytest.raises(FileExistsError):
        _write(directory)


def test_manifest_directory_must_match_dataset_and_version(tmp_path: Path) -> None:
    directory = _dataset_dir(tmp_path)
    with pytest.raises(ValueError, match="v2"):
        _write(directory, version=2)
    with pytest.raises(ValueError, match="no output files"):
        empty = tmp_path / "data/curated/bitext/v1"
        empty.mkdir(parents=True)
        _write(empty, dataset="curated/bitext")


def test_file_and_code_hashes(tmp_path: Path) -> None:
    path = tmp_path / "x.bin"
    path.write_bytes(b"x" * 3_000_000)
    assert sha256_file(path) == hashlib.sha256(b"x" * 3_000_000).hexdigest()
    version = git_code_version(Path(__file__).resolve().parents[2])
    assert re.fullmatch(r"[0-9a-f]{40}(-dirty)?", version)


# --- sealed fingerprint-index writer (B0 build/freeze/audit) ----------------------------------


@pytest.fixture
def guard(tmp_path: Path) -> AccessGuard:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/roadmap.md").write_text(ROADMAP)
    raw = tmp_path / "data/raw/twitter/sample.csv"
    raw.parent.mkdir(parents=True)
    raw.write_text("tweet_id,text\n1,hello\n")
    config = DataAccessConfig.model_validate(
        {
            "version": 1,
            "protected_datasets": [
                {"name": "twitter_test_threads", "root": "data/curated/twitter_test"}
            ],
            "raw_sources": ["data/raw/twitter"],
            "sealed_index_root": "data/audit/sealed",
            "access_ledger": "data/audit/access_ledger.jsonl",
            "freeze_registry": "data/audit/freeze_registry.jsonl",
            "test_read_ledger": "docs/roadmap.md",
            "milestones": ["milestone-1"],
        }
    )
    return AccessGuard(config, repo_root=tmp_path, clock=lambda: NOW, code_version="test-sha")


PROVENANCE = SealedIndexProvenance(
    fingerprint_method="minhash_lsh",
    preprocessing_version=PREPROCESSING_VERSION,
    sources={"data/raw/twitter/sample.csv": SHA},
    configs={"configs/pools.yaml": SHA, "configs/leakage.yaml": "b" * 64},
)
MEMBERS = {"100": [fp("refund-a"), fp("refund-b")], "101": [fp("late-order")]}


def _seal(
    guard: AccessGuard,
    members: dict[str, list[str]] = MEMBERS,
    provenance: SealedIndexProvenance = PROVENANCE,
    extra_provenance: dict[str, str] | None = None,
) -> FreezeRecord:
    with guard.build(TEST_THREADS, reason="B2 test threads") as session:
        session.read_raw("data/raw/twitter/sample.csv")
        session.write("threads/part-0.parquet", b"PAR1 test rows PAR1")
        return seal_fingerprint_index(
            guard, session, members, provenance, extra_provenance=extra_provenance
        )


def test_sealed_index_records_provenance_and_checksums(guard: AccessGuard, tmp_path: Path) -> None:
    record = _seal(guard, extra_provenance={"pool_rules": "pools.yaml v1"})
    assert record == guard.frozen_record(TEST_THREADS)
    assert record.index.membership_count == 2

    index_bytes = (tmp_path / "data/audit/sealed/twitter_test_threads@1/index.json").read_bytes()
    assert hashlib.sha256(index_bytes).hexdigest() == record.index.index_sha256
    index = json.loads(index_bytes)
    assert index["members"] == {key: sorted(value) for key, value in MEMBERS.items()}

    manifest_bytes_ = (tmp_path / "data/curated/twitter_test/v1/_manifest.json").read_bytes()
    assert hashlib.sha256(manifest_bytes_).hexdigest() == record.manifest_sha256
    manifest = json.loads(manifest_bytes_)
    assert SealedIndexProvenance.from_provenance(manifest["provenance"]) == PROVENANCE
    assert manifest["provenance"]["pool_rules"] == "pools.yaml v1"
    assert manifest["index"] == record.index.model_dump(mode="json")
    assert manifest["files"] == {
        "threads/part-0.parquet": hashlib.sha256(b"PAR1 test rows PAR1").hexdigest()
    }


@pytest.mark.parametrize(
    "members",
    [
        {"100": ["where is my refund"]},  # text, not a digest
        {"100": ["fp-a"]},
        {"thread 100": [fp("x")]},
        {},
    ],
)
def test_sealed_index_refuses_text_or_malformed_members(
    guard: AccessGuard, tmp_path: Path, members: dict[str, list[str]]
) -> None:
    with pytest.raises(ValueError):
        _seal(guard, members)
    assert guard.frozen_record(TEST_THREADS) is None
    assert not (tmp_path / "data/audit/sealed").exists()


def test_sealed_index_refuses_provenance_collisions(guard: AccessGuard) -> None:
    with pytest.raises(ValueError, match="reserved"):
        _seal(guard, extra_provenance={"source:other.csv": SHA})
    assert guard.frozen_record(TEST_THREADS) is None


def test_sealed_index_refuses_fingerprints_from_another_preprocessing_version(
    guard: AccessGuard,
) -> None:
    stale = PROVENANCE.model_copy(update={"preprocessing_version": 99})
    with pytest.raises(ValueError, match="preprocessing"):
        _seal(guard, provenance=stale)
    assert guard.frozen_record(TEST_THREADS) is None


def test_audit_after_sealing_returns_candidate_side_exclusions_only(guard: AccessGuard) -> None:
    _seal(guard)
    candidates = {
        "100:3": [fp("unrelated")],  # an ordinary candidate; IDs differ from members
        "c-dup": [fp("other"), fp("refund-b")],
        "c-clean": [fp("other")],
        "101": [],  # same thread ID as a sealed member
    }
    with guard.audit("C3 candidate audit") as audit:
        result = audit.check(candidates)
    excluded = {(e.candidate_id, e.reason) for e in result.excluded}
    assert excluded == {("c-dup", "duplicate_fingerprint"), ("101", "thread_id")}
    payload = result.model_dump_json()
    assert '"100"' not in payload  # no member the caller did not send
    assert fp("refund-a") not in payload and fp("refund-b") not in payload
    assert result.index_identities == ["twitter_test_threads@1"]


def test_changed_sealed_index_fails_closed(guard: AccessGuard, tmp_path: Path) -> None:
    _seal(guard)
    index = tmp_path / "data/audit/sealed/twitter_test_threads@1/index.json"
    index.chmod(0o644)
    index.write_bytes(index.read_bytes().replace(b"101", b"102"))
    with pytest.raises(StaleArtifactError), guard.audit("C3 candidate audit") as audit:
        audit.check({"c1": []})


def test_checker_exclusions_and_sealed_index_agree(guard: AccessGuard) -> None:
    """End to end: exclusions make the candidate side disjoint from the sealed test side."""
    rows = [
        row("200", "train", fp("hi")),
        row("201", "dev", fp("refund-a")),  # near-duplicate of test thread 100
        row("100", "test", fp("refund-a"), fp("refund-b")),
        row("101", "test", fp("late-order")),
    ]
    result = check_leakage(rows, protected_pools={"test"})
    assert [e.candidate_id for e in result.excluded] == ["201"]
    _seal(guard, {r.thread_id: list(r.clusters) for r in rows if r.pool == "test"})
    excluded = {e.candidate_id for e in result.excluded}
    kept = {r.item_id: list(r.clusters) for r in rows if r.pool != "test"}
    kept = {key: value for key, value in kept.items() if key not in excluded}
    with guard.audit("post-build verification") as audit:
        assert audit.check(kept).excluded == []
