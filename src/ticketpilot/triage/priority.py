"""Heuristic priority (v1): ordered phrase rules over the customer's turns (architecture §4)."""

import re
from collections.abc import Sequence
from functools import lru_cache

from ticketpilot.contracts.configs import PriorityRules
from ticketpilot.contracts.text import NormalizedTranscript
from ticketpilot.triage.keyword import customer_text


@lru_cache(maxsize=1024)
def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(phrase)}(?!\w)", re.IGNORECASE)


def default_priority(rules: PriorityRules, options: Sequence[str]) -> str:
    """The configured default if Chatwoot offers it, else the first offered option."""
    return rules.default if rules.default in options else options[0]


def choose_priority(
    transcript: NormalizedTranscript, rules: PriorityRules, options: Sequence[str]
) -> str:
    """The first rule with a matching phrase wins; anything not offered falls back to default."""
    text = customer_text(transcript)
    for rule in rules.rules:
        if any(_phrase_pattern(p).search(text) for p in rule.phrases):
            return rule.choice if rule.choice in options else default_priority(rules, options)
    return default_priority(rules, options)
