"""Config contracts: label mapping (interfaces.md §2) and priority rules (A4)."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from ticketpilot.contracts.configs import LabelMapping, PriorityRules, load_yaml_config

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "path",
    ["configs/label_mapping.yaml", "tests/fixtures/configs/label_mapping.yaml"],
)
def test_label_mappings_validate(path: str) -> None:
    mapping = load_yaml_config(REPO_ROOT / path, LabelMapping)
    assert mapping.account_labels


def test_repository_priority_rules_validate() -> None:
    rules = load_yaml_config(REPO_ROOT / "configs/priority_rules.yaml", PriorityRules)
    assert rules.default == "medium"
    assert [r.choice for r in rules.rules] == ["urgent", "high", "low"]


def test_v0_mapping_has_the_starting_candidate_labels() -> None:
    mapping = load_yaml_config(REPO_ROOT / "configs/label_mapping.yaml", LabelMapping)
    assert list(mapping.account_labels) == ["order", "shipping", "refund", "billing", "account"]


def mapping(**label: object) -> dict[str, Any]:
    return {"version": 1, "account_labels": {"billing": {"intents": [], **label}}}


def test_label_description_defaults_to_none() -> None:
    assert LabelMapping.model_validate(mapping()).account_labels["billing"].description is None


@pytest.mark.parametrize(
    "data",
    [
        mapping(weight=2),  # unknown field
        {"version": 1, "account_labels": {}},  # no labels
        {"version": -1, "account_labels": {"a": {"intents": []}}},
        {"version": 1, "account_labels": {"": {"intents": []}}},
    ],
)
def test_invalid_mappings_are_rejected(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        LabelMapping.model_validate(data)


def rules(**overrides: object) -> dict[str, Any]:
    data: dict[str, Any] = {
        "version": 1,
        "default": "medium",
        "confidence": 0.5,
        "rules": [{"choice": "high", "phrases": ["refund"]}],
    }
    data.update(overrides)
    return data


@pytest.mark.parametrize(
    "data",
    [
        rules(confidence=1.5),
        rules(rules=[{"choice": "high", "phrases": []}]),
        rules(rules=[{"choice": "high", "phrases": [" "]}]),
        rules(extra=True),
    ],
)
def test_invalid_priority_rules_are_rejected(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PriorityRules.model_validate(data)


def test_load_yaml_config_rejects_a_non_mapping(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(["a", "b"]), encoding="utf-8")
    with pytest.raises(ValueError, match="mapping"):
        load_yaml_config(path, LabelMapping)
