"""Access-guard contracts (B0): dataset identity, guard config, freeze and audit records."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from ticketpilot.contracts.access import (
    CandidateExclusion,
    DataAccessConfig,
    DatasetIdentity,
    LeakageAuditResult,
)
from ticketpilot.contracts.configs import load_yaml_config

REPO_ROOT = Path(__file__).resolve().parents[2]


def _config(**overrides: object) -> dict[str, Any]:
    config: dict[str, Any] = {
        "version": 1,
        "protected_datasets": [{"name": "twitter_test", "root": "data/labeled/twitter_test"}],
        "raw_sources": ["data/raw/twitter"],
        "sealed_index_root": "data/audit/sealed",
        "access_ledger": "data/audit/access_ledger.jsonl",
        "freeze_registry": "data/audit/freeze_registry.jsonl",
        "test_read_ledger": "docs/roadmap.md",
        "milestones": ["milestone-1"],
    }
    config.update(overrides)
    return config


def test_repository_data_access_config_validates() -> None:
    config = load_yaml_config(REPO_ROOT / "configs/data_access.yaml", DataAccessConfig)
    names = {dataset.name for dataset in config.protected_datasets}
    assert {"twitter_test", "bitext_test", "bitext_unseen_test"} <= names
    assert "data/raw/twitter" in config.raw_sources
    assert config.test_read_ledger == "docs/roadmap.md"
    assert config.milestones


@pytest.mark.parametrize("text", ["twitter_test@1", "bitext_unseen_test@12"])
def test_identity_round_trips(text: str) -> None:
    identity = DatasetIdentity.parse(text)
    assert identity.key == text


@pytest.mark.parametrize("text", ["twitter_test", "twitter_test@0", "Twitter@1", "a/b@1", "x@v1"])
def test_identity_rejects_malformed_keys(text: str) -> None:
    with pytest.raises(ValueError):
        DatasetIdentity.parse(text)


@pytest.mark.parametrize(
    "field,value",
    [
        ("raw_sources", ["/abs/raw"]),
        ("raw_sources", ["data/../outside"]),
        ("sealed_index_root", ""),
        ("milestones", []),
        ("milestones", ["milestone-1", "milestone-1"]),
        (
            "protected_datasets",
            [{"name": "a", "root": "data/a"}, {"name": "a", "root": "data/b"}],
        ),
    ],
)
def test_config_rejects_unsafe_or_ambiguous_values(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        DataAccessConfig.model_validate(_config(**{field: value}))


def test_config_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        DataAccessConfig.model_validate(_config(allow_audit_reads=True))


def test_audit_result_has_no_field_for_protected_content() -> None:
    fields = set(LeakageAuditResult.model_fields)
    assert fields == {
        "index_identities",
        "index_sha256",
        "candidates_checked",
        "excluded",
        "counts",
    }
    assert set(CandidateExclusion.model_fields) == {"candidate_id", "reason"}
