"""Shared ETL contracts (B1): dataset manifests, leakage-check results, sealed-index provenance."""

from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from ticketpilot.contracts.access import CandidateExclusion
from ticketpilot.contracts.datasets import (
    DatasetManifest,
    Fingerprint,
    LeakageCheckResult,
    MemberId,
    SealedIndexProvenance,
)

SHA = "a" * 64


def _check(**overrides: object) -> dict[str, Any]:
    check: dict[str, Any] = {
        "protected_pools": ["test"],
        "items_checked": 10,
        "threads_checked": 8,
        "clusters_checked": 12,
        "largest_cluster_items": 3,
        "thread_conflicts": 0,
        "cluster_conflicts": 0,
        "excluded": [{"candidate_id": "t9", "reason": "duplicate_cluster"}],
    }
    check.update(overrides)
    return check


def _manifest(**overrides: object) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "dataset": "curated/twitter",
        "version": 1,
        "created_at": "2026-12-14T12:00:00Z",
        "code_version": "0123abc",
        "inputs": {"data/raw/twitter/twcs/twcs.csv": SHA},
        "configs": {"configs/pools.yaml": SHA},
        "files": {"threads/part-0.parquet": SHA},
        "row_counts": {"train": 6, "dev": 2, "test": 1},
        "leakage_check": _check(),
    }
    manifest.update(overrides)
    return manifest


# --- leakage-check result ---------------------------------------------------------------------


def test_leakage_result_passes_only_without_conflicts() -> None:
    assert LeakageCheckResult.model_validate(_check()).passed
    assert not LeakageCheckResult.model_validate(_check(thread_conflicts=1)).passed
    assert not LeakageCheckResult.model_validate(_check(cluster_conflicts=2)).passed


def test_leakage_result_has_no_field_for_protected_ids() -> None:
    assert set(LeakageCheckResult.model_fields) == {
        "protected_pools",
        "items_checked",
        "threads_checked",
        "clusters_checked",
        "largest_cluster_items",
        "thread_conflicts",
        "cluster_conflicts",
        "excluded",
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"protected_pools": []},
        {"items_checked": -1},
        {"excluded": [{"candidate_id": "t9", "reason": "duplicate_cluster"}] * 2},
        {"items_checked": 0, "threads_checked": 0},
        {"secret_ids": ["t1"]},
    ],
)
def test_leakage_result_rejects_inconsistent_values(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        LeakageCheckResult.model_validate(_check(**overrides))


def test_candidate_exclusion_accepts_cluster_reason() -> None:
    exclusion = CandidateExclusion(candidate_id="t9", reason="duplicate_cluster")
    assert exclusion.reason == "duplicate_cluster"
    with pytest.raises(ValidationError):
        CandidateExclusion.model_validate({"candidate_id": "t9", "reason": "similar_text"})


# --- dataset manifest -------------------------------------------------------------------------


def test_manifest_round_trips() -> None:
    manifest = DatasetManifest.model_validate(_manifest(extra_counts={"company": {"Tesco": 4}}))
    assert DatasetManifest.model_validate_json(manifest.model_dump_json()) == manifest
    assert manifest.leakage_check.passed


@pytest.mark.parametrize(
    "overrides",
    [
        {"dataset": "raw/twitter"},
        {"dataset": "curated/Twitter"},
        {"dataset": "curated/twitter/v1"},
        {"version": 0},
        {"code_version": " "},
        {"inputs": {}},
        {"inputs": {"/abs/twcs.csv": SHA}},
        {"configs": {"configs/pools.yaml": "not-a-hash"}},
        {"files": {}},
        {"files": {"_manifest.json": SHA}},
        {"files": {"../escape.parquet": SHA}},
        {"row_counts": {}},
        {"row_counts": {"train": -1}},
        {"row_counts": {"train": 5, "dev": 2, "test": 1}},  # 8 rows, but 10 checked - 1 excluded
        {"leakage_check": _check(cluster_conflicts=1)},
        {"unknown": 1},
    ],
)
def test_manifest_rejects_invalid_or_leaking_content(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        DatasetManifest.model_validate(_manifest(**overrides))


# --- sealed-index provenance and member format ------------------------------------------------


def _provenance(**overrides: object) -> dict[str, Any]:
    provenance: dict[str, Any] = {
        "fingerprint_method": "minhash_lsh",
        "preprocessing_version": 1,
        "sources": {"data/raw/twitter/twcs/twcs.csv": SHA},
        "configs": {"configs/pools.yaml": SHA, "configs/leakage.yaml": "b" * 64},
    }
    provenance.update(overrides)
    return provenance


def test_index_provenance_flattens_to_strings_and_back() -> None:
    provenance = SealedIndexProvenance.model_validate(_provenance())
    flat = provenance.as_provenance()
    assert all(isinstance(key, str) and isinstance(value, str) for key, value in flat.items())
    assert flat["fingerprint_method"] == "minhash_lsh"
    assert flat["source:data/raw/twitter/twcs/twcs.csv"] == SHA
    assert flat["config:configs/leakage.yaml"] == "b" * 64
    extra = {**flat, "guide_version": "0"}  # other provenance keys are ignored
    assert SealedIndexProvenance.from_provenance(extra) == provenance


@pytest.mark.parametrize(
    "overrides",
    [
        {"fingerprint_method": "MinHash LSH"},
        {"preprocessing_version": 0},
        {"sources": {}},
        {"configs": {}},
        {"sources": {"data/../x.csv": SHA}},
    ],
)
def test_index_provenance_rejects_missing_or_unsafe_values(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SealedIndexProvenance.model_validate(_provenance(**overrides))


@pytest.mark.parametrize("value", ["minhash_lsh.b03:0123456789abcdef", "exact:" + "f" * 64])
def test_fingerprints_are_method_prefixed_hex_digests(value: str) -> None:
    assert TypeAdapter(Fingerprint).validate_python(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "fp-a",
        "exact:0123",  # too short to be a digest
        "exact:" + "F" * 16,
        "minhash:where is my refund",
        "exact:" + "0" * 65,
    ],
)
def test_fingerprints_cannot_carry_text(value: str) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(Fingerprint).validate_python(value)


@pytest.mark.parametrize("value", ["119237", "119237:3", "bitext-00017"])
def test_member_ids_accept_thread_and_item_ids(value: str) -> None:
    assert TypeAdapter(MemberId).validate_python(value) == value


@pytest.mark.parametrize("value", ["", "two words", ":leading", "x" * 129, "id\n"])
def test_member_ids_reject_free_text(value: str) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(MemberId).validate_python(value)
