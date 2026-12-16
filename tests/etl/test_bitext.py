"""B3 Bitext ETL: parsing, leader clustering, cluster-level split, protected partitions."""

import csv
import hashlib
import io
import json
import random
import re
from collections import Counter
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml
from pydantic import ValidationError

from ticketpilot.contracts.access import DataAccessConfig, DatasetIdentity
from ticketpilot.contracts.configs import BitextConfig, LeakageConfig, load_yaml_config
from ticketpilot.contracts.datasets import FINGERPRINT_PATTERN, DatasetManifest
from ticketpilot.etl.bitext import (
    BitextRecord,
    assign_splits,
    build_bitext,
    curate,
    leader_clusters,
    parse_bitext,
    protected_fingerprints,
)
from ticketpilot.etl.common import (
    LeakageRow,
    LeakageViolation,
    check_leakage,
    minhash_fingerprints,
)
from ticketpilot.eval.access import AccessDenied, AccessGuard
from ticketpilot.text import PREPROCESSING_VERSION, word_set

REPO_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
SOURCE = "data/raw/bitext/sample.csv"
COLUMNS = ["flags", "instruction", "category", "intent", "response"]

LEAKAGE = {
    "version": 1,
    "preprocessing_version": PREPROCESSING_VERSION,
    "exact": {"method": "exact_sha256"},
    "bitext_near_duplicate": {
        "method": "leader_jaccard",
        "threshold": 0.8,
        "order_salt": "test-leader",
    },
    "minhash": {"method": "minhash_lsh", "num_perm": 32, "bands": 8, "seed": 7},
    "conflict_policy": "exclude_non_protected",
}
BITEXT = {
    "version": 1,
    "source": SOURCE,
    "split_salt": "test-split",
    "fractions": {"train": 0.8, "dev": 0.1, "test": 0.1},
    "unseen_intents": ["switch_account"],
}


def leakage_config(**changes: object) -> LeakageConfig:
    return LeakageConfig.model_validate({**LEAKAGE, **changes})


def bitext_config(**changes: object) -> BitextConfig:
    return BitextConfig.model_validate({**BITEXT, **changes})


def csv_bytes(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def raw(instruction: str, intent: str, category: str = "ORDER", response: str = "ok") -> dict:
    return {
        "flags": "B",
        "instruction": instruction,
        "category": category,
        "intent": intent,
        "response": response,
    }


def record(item_id: str, text: str, intent: str = "cancel_order") -> BitextRecord:
    return BitextRecord(
        id=item_id, text=text, intent=intent, category="ORDER", flags="B", response="ok"
    )


# --- parsing and normalization ------------------------------------------------------------------


def test_parse_keeps_line_breaks_inside_fields_and_numbers_rows() -> None:
    data = csv_bytes(
        [
            raw("cancel order {{Order Number}}", "cancel_order", response="line one\nline two"),
            raw("  where is\tmy  refund ", "track_refund", category="REFUND "),
        ]
    )
    rows = parse_bitext(data)
    assert [r["id"] for r in rows] == ["bitext:00001", "bitext:00002"]
    assert rows[0]["response"] == "line one\nline two"


def test_parse_rejects_a_missing_column() -> None:
    data = b"flags,instruction,intent,response\nB,hi,greet,ok\n"
    with pytest.raises(ValueError, match="category"):
        parse_bitext(data)


def test_curate_masks_placeholders_and_collapses_whitespace() -> None:
    rows = parse_bitext(
        csv_bytes(
            [
                raw(
                    "  I am {{Person Name}},\tcancel order {{Order Number}} ",
                    " cancel_order ",
                    category=" ORDER ",
                    response="Hi {{Client First Name}}, order {{Order Number}}",
                )
            ]
        )
    )
    [item] = curate(rows)
    assert item.text == "I am [ENTITY], cancel order [NUMBER]"
    assert item.response == "Hi [ENTITY], order [NUMBER]"
    assert item.intent == "cancel_order"
    assert item.category == "ORDER"  # kept as in the source, only trimmed


# --- leader clustering: strict threshold, no transitive merge -----------------------------------


def _naive_leaders(
    items: list[tuple[str, frozenset[str]]], threshold: Fraction, order: list[str]
) -> dict[str, str]:
    """Reference implementation: compare with every earlier leader, take the first match."""
    sets = dict(items)
    leaders: list[str] = []
    result: dict[str, str] = {}
    for item_id in order:
        tokens = sets[item_id]
        for leader in leaders:
            other = sets[leader]
            union = len(tokens | other)
            if union == 0 or Fraction(len(tokens & other), union) >= threshold:
                result[item_id] = leader
                break
        else:
            leaders.append(item_id)
            result[item_id] = item_id
    return result


def test_exact_duplicates_share_a_cluster() -> None:
    items = [("a", word_set("cancel my order")), ("b", word_set("Cancel my ORDER"))]
    clusters = leader_clusters(items, threshold=0.8, order_salt="s")
    assert clusters["a"] == clusters["b"]


def test_no_transitive_merge() -> None:
    # b is close to a and to c, but a and c are not close: c must not join a through b.
    a = frozenset(f"w{i}" for i in range(1, 11))
    b = a - {"w10"} | {"x1"}
    c = b - {"w9"} | {"x2"}
    assert len(a & c) / len(a | c) < 0.8 <= len(a & b) / len(a | b)
    items = [("a", a), ("b", b), ("c", c)]
    salt = next(
        s
        for s in (f"salt{i}" for i in range(1000))
        if leader_clusters(items, threshold=0.8, order_salt=s)["a"] == "a"
        and leader_clusters(items, threshold=0.8, order_salt=s)["b"] == "a"
    )
    clusters = leader_clusters(items, threshold=0.8, order_salt=salt)
    assert clusters["c"] != clusters["a"]


def test_leader_clusters_match_the_naive_algorithm_and_ignore_input_order() -> None:
    rng = random.Random(3)
    vocab = [f"t{i}" for i in range(14)]
    items = [(f"i{n:03d}", frozenset(rng.sample(vocab, rng.randint(0, 6)))) for n in range(300)]
    clusters = leader_clusters(items, threshold=0.75, order_salt="salt")
    shuffled = items[:]
    rng.shuffle(shuffled)
    assert leader_clusters(shuffled, threshold=0.75, order_salt="salt") == clusters
    order = sorted(
        (item_id for item_id, _ in items),
        key=lambda i: hashlib.sha256(f"salt:{i}".encode()).hexdigest(),
    )
    assert clusters == _naive_leaders(items, Fraction(3, 4), order)
    assert len(set(clusters.values())) < len(items)  # the test exercises real merges


# --- split assignment ---------------------------------------------------------------------------


def _many(intent: str, n: int, prefix: str) -> list[BitextRecord]:
    return [
        record(f"{prefix}{i:04d}", f"{intent} words {i} unique{i} more{i}", intent)
        for i in range(n)
    ]


def test_split_is_stratified_by_intent_and_keeps_clusters_whole() -> None:
    records = _many("cancel_order", 400, "c") + _many("track_refund", 200, "r")
    records += _many("switch_account", 5, "s")
    clusters = {r.id: r.id for r in records}
    # one multi-item cluster: all its items must share a split
    for member in ("c0001", "c0002", "c0003"):
        clusters[member] = "c0001"
    splits = assign_splits(records, clusters, bitext_config())
    assert len({splits[m] for m in ("c0001", "c0002", "c0003")}) == 1
    for intent, n in (("cancel_order", 400), ("track_refund", 200)):
        counts = Counter(splits[r.id] for r in records if r.intent == intent)
        assert abs(counts["train"] - 0.8 * n) <= 3
        assert abs(counts["dev"] - 0.1 * n) <= 3
        assert abs(counts["test"] - 0.1 * n) <= 3


def test_unseen_intents_are_held_out_entirely() -> None:
    records = _many("cancel_order", 50, "c") + _many("switch_account", 20, "s")
    clusters = {r.id: r.id for r in records}
    clusters["c0000"] = "s0000"  # a seen item that duplicates a held-out one
    splits = assign_splits(records, clusters, bitext_config())
    assert {splits[r.id] for r in records if r.intent == "switch_account"} == {"unseen_test"}
    assert "unseen_test" not in {splits[r.id] for r in records if r.intent != "switch_account"}
    # the duplicate is never put in test, so the leakage check can exclude it instead
    assert splits["c0000"] in {"train", "dev"}


def test_unknown_unseen_intent_fails() -> None:
    records = _many("cancel_order", 10, "c")
    with pytest.raises(ValueError, match="switch_account"):
        assign_splits(records, {r.id: r.id for r in records}, bitext_config())


def test_split_does_not_depend_on_row_order() -> None:
    records = _many("cancel_order", 120, "c")
    clusters = {r.id: r.id for r in records}
    first = assign_splits(records, clusters, bitext_config(unseen_intents=["cancel_order"]))
    assert set(first.values()) == {"unseen_test"}
    config = bitext_config(unseen_intents=["switch_account"])
    records += _many("switch_account", 5, "s")
    clusters = {r.id: r.id for r in records}
    shuffled = records[::-1]
    assert assign_splits(records, clusters, config) == assign_splits(shuffled, clusters, config)


# --- fingerprints -------------------------------------------------------------------------------


def test_minhash_fingerprints_are_method_prefixed_and_deterministic() -> None:
    config = leakage_config().minhash
    prints = minhash_fingerprints(word_set("please cancel my order now"), config)
    assert len(prints) == config.bands
    assert all(re.fullmatch(FINGERPRINT_PATTERN, p) for p in prints)
    assert prints == minhash_fingerprints(word_set("Please CANCEL my order now"), config)
    assert minhash_fingerprints(frozenset(), config) == []


def test_near_duplicates_usually_share_a_band() -> None:
    config = leakage_config(
        minhash={"method": "minhash_lsh", "num_perm": 128, "bands": 16, "seed": 1}
    ).minhash
    base = [f"w{i}" for i in range(20)]
    shared = 0
    for k in range(50):
        a = frozenset([*base, f"a{k}"])
        b = frozenset([*base, f"b{k}"])  # Jaccard 20/22 ≈ 0.91
        shared += bool(set(minhash_fingerprints(a, config)) & set(minhash_fingerprints(b, config)))
    assert shared >= 45


def test_protected_fingerprints_hold_no_text() -> None:
    item = record("bitext:00009", "cancel order [NUMBER]")
    prints = protected_fingerprints([item], leakage_config())["bitext:00009"]
    assert prints[0].startswith("exact_sha256:")
    assert all(re.fullmatch(FINGERPRINT_PATTERN, p) for p in prints)
    assert not any("cancel" in p for p in prints)


# --- configs ------------------------------------------------------------------------------------


def test_repository_configs_are_valid_and_match_the_preprocessing_version() -> None:
    leakage = load_yaml_config(REPO_ROOT / "configs/leakage.yaml", LeakageConfig)
    bitext = load_yaml_config(REPO_ROOT / "configs/bitext.yaml", BitextConfig)
    assert leakage.preprocessing_version == PREPROCESSING_VERSION
    assert set(bitext.unseen_intents) == {
        "check_cancellation_fee",
        "newsletter_subscription",
        "switch_account",
    }
    assert bitext.fractions == {"train": 0.8, "dev": 0.1, "test": 0.1}
    assert leakage.bitext_near_duplicate.threshold == 0.8


@pytest.mark.parametrize(
    "changes",
    [
        {"fractions": {"train": 0.8, "dev": 0.1, "test": 0.2}},
        {"fractions": {"train": 0.9, "dev": 0.1}},
        {"fractions": {"train": 1.0, "dev": 0.0, "test": 0.0}},
        {"unseen_intents": []},
        {"unseen_intents": ["a", "a"]},
        {"surprise": 1},
    ],
)
def test_invalid_bitext_configs_are_rejected(changes: dict) -> None:
    with pytest.raises(ValidationError):
        bitext_config(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"minhash": {"method": "minhash_lsh", "num_perm": 30, "bands": 8, "seed": 1}},
        {
            "bitext_near_duplicate": {
                "method": "leader_jaccard",
                "threshold": 0.0,
                "order_salt": "s",
            }
        },
        {"conflict_policy": "move_to_test"},
    ],
)
def test_invalid_leakage_configs_are_rejected(changes: dict) -> None:
    with pytest.raises(ValidationError):
        leakage_config(**changes)


# --- the whole job, through the B0 guard --------------------------------------------------------


def _rows() -> list[dict[str, str]]:
    rows = []
    for intent, n in (("cancel_order", 120), ("track_refund", 80)):
        rows += [raw(f"{intent} please item{i} code{i} ref{i}", intent) for i in range(n)]
    rows += [raw(f"switch account to plan{i} tier{i} now{i}", "switch_account") for i in range(15)]
    rows.append(raw("cancel_order please item0 code0 ref0", "cancel_order"))  # exact duplicate
    rows.append(raw("switch account to plan0 tier0 now0", "cancel_order"))  # dup of held-out
    rows.append(raw("Hi {{Person Name}},\nmultiline   text here", "track_refund"))
    return rows


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/leakage.yaml").write_text(yaml.safe_dump(LEAKAGE))
    (tmp_path / "configs/bitext.yaml").write_text(yaml.safe_dump(BITEXT))
    source = tmp_path / SOURCE
    source.parent.mkdir(parents=True)
    source.write_bytes(csv_bytes(_rows()))
    return tmp_path


def _guard(repo: Path) -> AccessGuard:
    config = DataAccessConfig.model_validate(
        {
            "version": 1,
            "protected_datasets": [
                {"name": "bitext_test", "root": "data/curated/bitext_test"},
                {"name": "bitext_unseen_test", "root": "data/curated/bitext_unseen_test"},
            ],
            "raw_sources": ["data/raw/bitext"],
            "sealed_index_root": "data/audit/sealed",
            "access_ledger": "data/audit/access_ledger.jsonl",
            "freeze_registry": "data/audit/freeze_registry.jsonl",
            "test_read_ledger": "docs/roadmap.md",
            "milestones": ["milestone-1"],
        }
    )
    return AccessGuard(config, repo_root=repo, clock=lambda: NOW, code_version="test-sha")


def test_build_writes_train_dev_and_freezes_both_test_partitions(repo: Path) -> None:
    guard = _guard(repo)
    summary = build_bitext(repo, version=1, guard=guard, code_version="test-sha")
    curated = repo / "data/curated/bitext/v1"

    manifest = DatasetManifest.model_validate_json((curated / "_manifest.json").read_text())
    assert manifest.dataset == "curated/bitext"
    assert set(manifest.files) == {"train.parquet", "dev.parquet"}
    assert set(manifest.row_counts) == {"train", "dev", "test", "unseen_test"}
    assert manifest.row_counts["unseen_test"] == 15
    assert manifest.leakage_check.passed
    assert manifest.leakage_check.largest_cluster_items >= 2
    # the cancel_order copy of a held-out sentence is excluded, never kept in train/dev
    assert len(manifest.leakage_check.excluded) >= 1
    assert set(manifest.configs) == {"configs/bitext.yaml", "configs/leakage.yaml"}
    assert set(manifest.inputs) == {SOURCE}
    assert summary["row_counts"] == manifest.row_counts

    for split in ("train", "dev"):
        table = pq.read_table(io.BytesIO(guard.open_development(curated / f"{split}.parquet")))
        assert table.column_names == [
            "id",
            "text",
            "intent",
            "category",
            "flags",
            "response",
            "dup_cluster",
            "split",
        ]
        assert set(table.column("split").to_pylist()) == {split}
        assert "{{" not in " ".join(table.column("text").to_pylist())
        excluded = {e.candidate_id for e in manifest.leakage_check.excluded}
        assert not excluded & set(table.column("id").to_pylist())

    for identity in ("bitext_test@1", "bitext_unseen_test@1"):
        record = guard.frozen_record(DatasetIdentity.parse(identity))
        assert record is not None
        assert record.index.membership_count > 0
    test_file = repo / "data/curated/bitext_test/v1/test.parquet"
    with pytest.raises(AccessDenied):
        guard.open_development(test_file)


def test_test_rows_never_reach_train_or_dev_and_are_findable_by_audit(repo: Path) -> None:
    guard = _guard(repo)
    build_bitext(repo, version=1, guard=guard, code_version="test-sha")
    curated = repo / "data/curated/bitext/v1"
    ids = set()
    texts = []
    for split in ("train", "dev"):
        table = pq.read_table(io.BytesIO(guard.open_development(curated / f"{split}.parquet")))
        ids |= set(table.column("id").to_pylist())
        texts += table.column("text").to_pylist()
    leakage = leakage_config()
    # exact fingerprints only: MinHash bands are an over-inclusive approximation by design
    candidates = {
        f"cand{i}": protected_fingerprints([record("x", text)], leakage)["x"][:1]
        for i, text in enumerate(texts)
    }
    with guard.audit("B3 test") as audit:
        result = audit.check(candidates)
    assert result.excluded == []  # no kept train/dev text is a sealed test member's text
    assert not ids & {"cand-x"}
    held_out = record("cand-x", "switch account to plan3 tier3 now3")
    with guard.audit("B3 test") as audit:
        result = audit.check(protected_fingerprints([held_out], leakage))
    assert [e.reason for e in result.excluded] == ["duplicate_fingerprint"]


def test_rebuilding_a_version_is_refused(repo: Path) -> None:
    guard = _guard(repo)
    build_bitext(repo, version=1, guard=guard, code_version="test-sha")
    with pytest.raises((FileExistsError, AccessDenied)):
        build_bitext(repo, version=1, guard=guard, code_version="test-sha")


def test_a_preprocessing_mismatch_stops_before_any_read(repo: Path) -> None:
    stale = {**LEAKAGE, "preprocessing_version": PREPROCESSING_VERSION + 1}
    (repo / "configs/leakage.yaml").write_text(yaml.safe_dump(stale))
    guard = _guard(repo)
    with pytest.raises(ValueError, match="preprocessing"):
        build_bitext(repo, version=1, guard=guard, code_version="test-sha")
    assert not (repo / "data/audit/access_ledger.jsonl").exists()


def test_a_cluster_spanning_two_protected_splits_fails_the_job(repo: Path) -> None:
    # one sentence in both a held-out intent and a seen intent that lands in test
    records = [record("a", "same words here", "switch_account")]
    records += [record(f"b{i}", f"filler {i} x{i} y{i}") for i in range(30)]
    clusters = {r.id: r.id for r in records}
    clusters["b0"] = "a"
    config = bitext_config()
    splits = assign_splits(records, clusters, config)
    assert splits["b0"] != "test"  # the assignment avoids the conflict by construction
    # had it landed in test, the cluster would span two protected splits and fail the job
    with pytest.raises(LeakageViolation):
        check_leakage(
            [LeakageRow("a", "a", "unseen_test", ("k",)), LeakageRow("b", "b", "test", ("k",))],
            {"test", "unseen_test"},
        )


def test_summary_holds_counts_only(repo: Path) -> None:
    summary = build_bitext(repo, version=1, guard=_guard(repo), code_version="test-sha")
    text = json.dumps(summary)
    assert "please" not in text and "switch account" not in text
