"""Heuristic priority rules (architecture §4, configs/priority_rules.yaml)."""

from pathlib import Path

import pytest

from ticketpilot.contracts.configs import PriorityRules, load_yaml_config
from ticketpilot.contracts.text import NormalizedTranscript, Turn
from ticketpilot.text import normalize_transcript
from ticketpilot.triage.priority import choose_priority, default_priority

REPO_ROOT = Path(__file__).resolve().parents[2]
OPTIONS = ["urgent", "high", "medium", "low"]


@pytest.fixture(scope="module")
def rules() -> PriorityRules:
    return load_yaml_config(REPO_ROOT / "configs/priority_rules.yaml", PriorityRules)


def transcript(*texts: str) -> NormalizedTranscript:
    return normalize_transcript(
        [Turn(role="customer" if i % 2 == 0 else "agent", text=t) for i, t in enumerate(texts)]
    )


@pytest.mark.parametrize(
    ("text", "choice"),
    [
        ("Your site is down and I can't pay", "urgent"),
        ("I think my account was HACKED", "urgent"),
        ("I was charged twice for order 1043, I want a refund", "high"),
        ("my parcel never arrived", "high"),
        ("thanks, great service", "low"),
        ("what are your opening hours?", "medium"),
    ],
)
def test_rules_with_the_repository_config(rules: PriorityRules, text: str, choice: str) -> None:
    assert choose_priority(transcript(text), rules, OPTIONS) == choice


def test_first_matching_rule_wins(rules: PriorityRules) -> None:
    # "refund" (high) and "thanks" (low): high comes first in the rule order.
    assert choose_priority(transcript("thanks, but I need a refund"), rules, OPTIONS) == "high"


def test_agent_turns_are_ignored(rules: PriorityRules) -> None:
    assert choose_priority(transcript("hi", "sorry about the outage"), rules, OPTIONS) == "medium"


def test_phrases_match_whole_words(rules: PriorityRules) -> None:
    assert choose_priority(transcript("my refundable ticket"), rules, OPTIONS) == "medium"


def test_choice_outside_the_options_falls_back(rules: PriorityRules) -> None:
    assert choose_priority(transcript("refund"), rules, ["medium", "low"]) == "medium"


def test_default_priority_uses_first_option_if_default_is_missing(rules: PriorityRules) -> None:
    assert default_priority(rules, OPTIONS) == "medium"
    assert default_priority(rules, ["p1", "p2"]) == "p1"
