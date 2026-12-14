"""B0 access guard: build/freeze, audit and milestone-report modes (docs/data.md §5)."""

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ticketpilot.contracts.access import DataAccessConfig, DatasetIdentity
from ticketpilot.eval.access import AccessDenied, AccessGuard, StaleArtifactError

TEST_SET = DatasetIdentity.parse("twitter_test@1")
ROADMAP = """# Roadmap

## Test-set reads

Every read of a frozen test set is logged here.

| Date | Milestone | Test set (version, hash) | Models evaluated | Report |
|---|---|---|---|---|
| — | — | — | — | — |

## Decisions log

| Date | Decision | Reason |
|---|---|---|
| 2026-10-20 | something | because |
"""


def _write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data)
    else:
        path.write_bytes(data)
    return path


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _write(tmp_path / "docs/roadmap.md", ROADMAP)
    _write(tmp_path / "data/raw/twitter/sample.csv", "tweet_id,text\n1,hello\n")
    _write(tmp_path / "data/curated/twitter/v1/train.jsonl", '{"thread_id": "t9"}\n')
    return tmp_path


def _guard(repo: Path) -> AccessGuard:
    config = DataAccessConfig.model_validate(
        {
            "version": 1,
            "protected_datasets": [
                {"name": "twitter_test", "root": "data/labeled/twitter_test"},
                {"name": "bitext_test", "root": "data/curated/bitext_test"},
            ],
            "raw_sources": ["data/raw/twitter"],
            "sealed_index_root": "data/audit/sealed",
            "access_ledger": "data/audit/access_ledger.jsonl",
            "freeze_registry": "data/audit/freeze_registry.jsonl",
            "test_read_ledger": "docs/roadmap.md",
            "milestones": ["milestone-1", "milestone-2"],
        }
    )
    return AccessGuard(
        config,
        repo_root=repo,
        clock=lambda: datetime(2026, 12, 14, 12, 0, tzinfo=UTC),
        code_version="test-sha",
    )


@pytest.fixture
def guard(repo: Path) -> AccessGuard:
    return _guard(repo)


@pytest.fixture
def frozen(guard: AccessGuard) -> AccessGuard:
    """A guard with twitter_test@1 built and frozen (members t1, t2)."""
    with guard.build(TEST_SET, reason="C1 reference labeling") as session:
        raw = session.read_raw("data/raw/twitter/sample.csv")
        assert raw.startswith(b"tweet_id")
        session.write("labels.jsonl", b'{"item_id": "t1:2", "labels": ["refund"]}\n')
        session.freeze(
            members={"t1": ["fp-a"], "t2": ["fp-b", "fp-c"]},
            provenance={"source_sha256": "abc", "guide_version": "0"},
        )
    return guard


def _ledger_events(repo: Path) -> list[dict[str, str]]:
    path = repo / "data/audit/access_ledger.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def _read_rows(repo: Path) -> list[str]:
    text = (repo / "docs/roadmap.md").read_text()
    section = text.split("## Test-set reads", 1)[1].split("## Decisions log", 1)[0]
    return [line for line in section.splitlines() if line.startswith("| 2026")]


# --- ordinary development reads -------------------------------------------------------------


def test_development_reads_unprotected_files(guard: AccessGuard, repo: Path) -> None:
    data = guard.open_development(repo / "data/curated/twitter/v1/train.jsonl")
    assert data == b'{"thread_id": "t9"}\n'


@pytest.mark.parametrize(
    "path",
    [
        "data/labeled/twitter_test/v1/labels.jsonl",
        "data/curated/bitext_test/v3/part-0.parquet",
        "data/raw/twitter/sample.csv",
        "data/audit/sealed/twitter_test@1/index.json",
        "data/audit/freeze_registry.jsonl",
        "data/curated/twitter/../../labeled/twitter_test/v1/labels.jsonl",
    ],
)
def test_development_cannot_open_protected_paths(
    frozen: AccessGuard, repo: Path, path: str
) -> None:
    with pytest.raises(AccessDenied):
        frozen.open_development(repo / path)


def test_development_cannot_open_a_symlink_into_a_protected_root(
    frozen: AccessGuard, repo: Path
) -> None:
    link = repo / "data/curated/twitter/v1/shortcut.jsonl"
    link.symlink_to(repo / "data/labeled/twitter_test/v1/labels.jsonl")
    with pytest.raises(AccessDenied):
        frozen.open_development(link)


def test_development_cannot_open_an_exported_copy_of_a_frozen_file(
    frozen: AccessGuard, repo: Path
) -> None:
    copy = repo / "data/curated/twitter/v1/copied.jsonl"
    shutil.copyfile(repo / "data/labeled/twitter_test/v1/labels.jsonl", copy)
    with pytest.raises(AccessDenied, match="frozen"):
        frozen.open_development(copy)


def test_denied_reads_are_logged(frozen: AccessGuard, repo: Path) -> None:
    with pytest.raises(AccessDenied):
        frozen.open_development(repo / "data/raw/twitter/sample.csv")
    last = _ledger_events(repo)[-1]
    assert last["operation"] == "develop_read"
    assert last["outcome"] == "denied"


# --- build and freeze -----------------------------------------------------------------------


def test_freeze_records_hashes_seals_the_index_and_makes_files_read_only(
    frozen: AccessGuard, repo: Path
) -> None:
    record = frozen.frozen_record(TEST_SET)
    assert record is not None
    assert set(record.files) == {"labels.jsonl", "_manifest.json"}
    assert record.index.membership_count == 2
    assert record.index.code_version == "test-sha"
    assert (repo / "data/audit/sealed/twitter_test@1/index.json").is_file()
    labels = repo / "data/labeled/twitter_test/v1/labels.jsonl"
    assert not os.access(labels, os.W_OK)
    operations = [event["operation"] for event in _ledger_events(repo)]
    assert operations[:4] == ["build_start", "build_read_raw", "build_write", "freeze"]


def test_build_cannot_reopen_a_frozen_identity(frozen: AccessGuard) -> None:
    with pytest.raises(AccessDenied, match="frozen"), frozen.build(TEST_SET, reason="again"):
        pass


def test_a_new_guard_instance_still_sees_the_freeze(frozen: AccessGuard, repo: Path) -> None:
    with pytest.raises(AccessDenied, match="frozen"), _guard(repo).build(TEST_SET, reason="x"):
        pass


def test_build_session_is_closed_after_freeze(guard: AccessGuard) -> None:
    with guard.build(TEST_SET, reason="C1") as session:
        session.write("labels.jsonl", b"x\n")
        session.freeze(members={"t1": []}, provenance={})
        with pytest.raises(AccessDenied):
            session.write("late.jsonl", b"y\n")


def test_build_rejects_unknown_identities(guard: AccessGuard) -> None:
    with pytest.raises(AccessDenied), guard.build(DatasetIdentity.parse("other@1"), reason="x"):
        pass


@pytest.mark.parametrize(
    "path",
    ["data/curated/twitter/v1/train.jsonl", "data/labeled/twitter_test/v1/labels.jsonl"],
)
def test_build_reads_only_raw_sources(frozen: AccessGuard, path: str) -> None:
    identity = DatasetIdentity.parse("bitext_test@1")
    with frozen.build(identity, reason="B3") as session, pytest.raises(AccessDenied):
        session.read_raw(path)


@pytest.mark.parametrize("name", ["../escape.jsonl", "/tmp/abs.jsonl", ""])
def test_build_writes_stay_inside_the_identity_directory(guard: AccessGuard, name: str) -> None:
    with guard.build(TEST_SET, reason="C1") as session, pytest.raises(AccessDenied):
        session.write(name, b"x")


def test_release_rejects_frozen_members_and_writes_the_rest(
    frozen: AccessGuard, repo: Path
) -> None:
    identity = DatasetIdentity.parse("bitext_test@1")
    with frozen.build(identity, reason="B2 rerun from raw") as session:
        with pytest.raises(AccessDenied, match="frozen"):
            session.release("data/curated/twitter/v2/dev.jsonl", b"leak", members=["t9", "t2"])
        assert not (repo / "data/curated/twitter/v2/dev.jsonl").exists()
        session.release("data/curated/twitter/v2/dev.jsonl", b"ok", members=["t9"])
    assert (repo / "data/curated/twitter/v2/dev.jsonl").read_bytes() == b"ok"


def test_release_cannot_target_a_protected_path(frozen: AccessGuard) -> None:
    identity = DatasetIdentity.parse("bitext_test@1")
    with frozen.build(identity, reason="B3") as session, pytest.raises(AccessDenied):
        session.release("data/labeled/twitter_test/v9/x.jsonl", b"x", members=[])


# --- leakage audit --------------------------------------------------------------------------


def test_audit_excludes_candidates_without_exporting_protected_content(
    frozen: AccessGuard,
) -> None:
    with frozen.audit(reason="B2 leakage check") as audit:
        result = audit.check({"t1": ["fp-z"], "c7": ["fp-c"], "c8": ["fp-q"]})
    excluded = {(e.candidate_id, e.reason) for e in result.excluded}
    assert excluded == {("t1", "thread_id"), ("c7", "duplicate_fingerprint")}
    assert result.candidates_checked == 3
    assert result.counts == {"thread_id": 1, "duplicate_fingerprint": 1}
    assert result.index_identities == ["twitter_test@1"]
    exported = result.model_dump_json()
    for protected in ("t2", "fp-a", "fp-b", "fp-c", "refund"):
        assert protected not in exported


def test_audit_has_no_route_to_frozen_files(frozen: AccessGuard, repo: Path) -> None:
    with frozen.audit(reason="x") as audit:
        public = {name for name in dir(audit) if not name.startswith("_")}
        assert public == {"check"}
        with pytest.raises(AccessDenied):
            frozen.open_development(repo / "data/labeled/twitter_test/v1/labels.jsonl")


def test_audit_fails_closed_when_an_index_is_missing(frozen: AccessGuard, repo: Path) -> None:
    index = repo / "data/audit/sealed/twitter_test@1/index.json"
    index.chmod(0o644)
    index.unlink()
    with frozen.audit(reason="x") as audit, pytest.raises(StaleArtifactError):
        audit.check({"c1": []})


def test_audit_fails_closed_when_an_index_was_changed(frozen: AccessGuard, repo: Path) -> None:
    index = repo / "data/audit/sealed/twitter_test@1/index.json"
    index.chmod(0o644)
    index.write_text('{"members": {}}')
    with frozen.audit(reason="x") as audit, pytest.raises(StaleArtifactError):
        audit.check({"c1": []})


def test_audit_with_nothing_frozen_reports_no_exclusions(guard: AccessGuard) -> None:
    with guard.audit(reason="before freeze") as audit:
        result = audit.check({"c1": ["fp"]})
    assert result.excluded == []
    assert result.index_identities == []


# --- milestone report -----------------------------------------------------------------------


@pytest.mark.parametrize("milestone", ["", "milestone-9", "dev-peek"])
def test_report_requires_a_permitted_milestone(frozen: AccessGuard, milestone: str) -> None:
    with (
        pytest.raises(AccessDenied, match="milestone"),
        frozen.report(milestone=milestone, identity=TEST_SET, models=["keyword"]),
    ):
        pass


def test_report_requires_declared_models(frozen: AccessGuard) -> None:
    with (
        pytest.raises(AccessDenied, match="models"),
        frozen.report(milestone="milestone-1", identity=TEST_SET, models=[]),
    ):
        pass


def test_report_requires_a_frozen_dataset(guard: AccessGuard, repo: Path) -> None:
    with (
        pytest.raises(AccessDenied, match="frozen"),
        guard.report(milestone="milestone-1", identity=TEST_SET, models=["keyword"]),
    ):
        pass
    assert _read_rows(repo) == []


def test_report_logs_the_read_before_opening_and_completes_it(
    frozen: AccessGuard, repo: Path
) -> None:
    with frozen.report(
        milestone="milestone-1", identity=TEST_SET, models=["keyword", "tfidf_lr"]
    ) as report:
        (row,) = _read_rows(repo)
        assert "started" in row
        assert report.open("labels.jsonl").startswith(b'{"item_id"')
    (row,) = _read_rows(repo)
    assert row.startswith("| 2026-12-14 | milestone-1 | twitter_test@1 (sha256:")
    assert "| keyword, tfidf_lr |" in row
    assert "ok (read " in row
    roadmap = (repo / "docs/roadmap.md").read_text()
    assert "| — | — | — | — | — |" not in roadmap
    assert "| 2026-10-20 | something | because |" in roadmap


def test_a_failed_report_keeps_its_ledger_entry(frozen: AccessGuard, repo: Path) -> None:
    with (
        pytest.raises(RuntimeError, match="boom"),
        frozen.report(milestone="milestone-1", identity=TEST_SET, models=["keyword"]),
    ):
        raise RuntimeError("boom")
    (row,) = _read_rows(repo)
    assert "failed: RuntimeError" in row


def test_report_rejects_a_frozen_file_that_changed(frozen: AccessGuard, repo: Path) -> None:
    labels = repo / "data/labeled/twitter_test/v1/labels.jsonl"
    labels.chmod(0o644)
    labels.write_bytes(b"tampered\n")
    with (
        pytest.raises(StaleArtifactError),
        frozen.report(milestone="milestone-1", identity=TEST_SET, models=["keyword"]) as report,
    ):
        report.open("labels.jsonl")
    (row,) = _read_rows(repo)
    assert "failed: StaleArtifactError" in row


def test_report_opens_only_files_of_the_frozen_dataset(frozen: AccessGuard) -> None:
    with (
        frozen.report(milestone="milestone-1", identity=TEST_SET, models=["m"]) as report,
        pytest.raises(AccessDenied),
    ):
        report.open("../../../raw/twitter/sample.csv")


def test_one_successful_read_per_milestone_and_dataset(frozen: AccessGuard, repo: Path) -> None:
    with pytest.raises(RuntimeError), frozen.report("milestone-1", TEST_SET, ["m"]):
        raise RuntimeError("retry allowed after failure")
    with frozen.report("milestone-1", TEST_SET, ["m"]):
        pass
    with (
        pytest.raises(AccessDenied, match="already"),
        frozen.report("milestone-1", TEST_SET, ["m"]),
    ):
        pass
    with frozen.report("milestone-2", TEST_SET, ["m"]):
        pass
    rows = _read_rows(repo)
    assert len(rows) == 3
    assert ["failed" in rows[0], "ok" in rows[1], "ok" in rows[2]] == [True, True, True]


def test_ledger_rows_are_appended_never_rewritten(frozen: AccessGuard, repo: Path) -> None:
    with frozen.report("milestone-1", TEST_SET, ["m"]):
        pass
    first = _read_rows(repo)
    with frozen.report("milestone-2", TEST_SET, ["m"]):
        pass
    assert _read_rows(repo)[: len(first)] == first


def test_report_fails_closed_without_a_ledger_table(frozen: AccessGuard, repo: Path) -> None:
    (repo / "docs/roadmap.md").write_text("# Roadmap\n")
    with (
        pytest.raises(AccessDenied, match="ledger"),
        frozen.report("milestone-1", TEST_SET, ["m"]),
    ):
        pass


def test_ledger_edits_touch_only_the_ledger_table(frozen: AccessGuard, repo: Path) -> None:
    before = (repo / "docs/roadmap.md").read_text()
    with frozen.report("milestone-1", TEST_SET, ["m"]):
        pass
    after = (repo / "docs/roadmap.md").read_text()
    (row,) = _read_rows(repo)
    assert after == before.replace("| — | — | — | — | — |", row)


def test_the_repository_roadmap_is_a_valid_ledger(frozen: AccessGuard, repo: Path) -> None:
    real = Path(__file__).resolve().parents[2] / "docs/roadmap.md"
    shutil.copyfile(real, repo / "docs/roadmap.md")
    with frozen.report("milestone-1", TEST_SET, ["keyword"]):
        pass
    text = (repo / "docs/roadmap.md").read_text()
    section = text.split("## Test-set reads", 1)[1].split("\n## ", 1)[0]
    assert "| milestone-1 | twitter_test@1 (sha256:" in section
    assert text.replace(section, "") == real.read_text().replace(
        real.read_text().split("## Test-set reads", 1)[1].split("\n## ", 1)[0], ""
    )
