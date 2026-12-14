"""`keyword` family, phase 0: label names matched in the customer's turns (architecture §4).

A non-ML baseline. Its returned score is a monotone transform of the hit count, not a
calibrated probability: one hit maps to Chatwoot's 0.5 display cutoff.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from ticketpilot.contracts.text import NormalizedTranscript

_NAME_SEPARATORS = r"[\s_-]+"


@dataclass(frozen=True)
class LabelScore:
    raw_score: float  # family-specific (keyword: number of hits)
    returned_score: float  # sent to Chatwoot; >= 0.5 is shown


class LabelScorer(Protocol):
    def score(
        self, transcript: NormalizedTranscript, labels: Sequence[str]
    ) -> dict[str, LabelScore]:
        """Score every requested (mapped) label in one pass."""
        ...


def hits_to_score(hits: int) -> float:
    """0 hits → 0; 1 → 0.5 (the display cutoff); more hits approach 1 and rank higher."""
    return hits / (hits + 1)


@lru_cache(maxsize=1024)
def label_pattern(name: str) -> re.Pattern[str]:
    """Whole-word, case-insensitive phrase for a label name; `_`/`-`/spaces are equivalent."""
    tokens = [re.escape(t) for t in re.split(_NAME_SEPARATORS, name.strip()) if t]
    phrase = _NAME_SEPARATORS.join(tokens)
    return re.compile(rf"(?<!\w){phrase}(?:s|es)?(?!\w)", re.IGNORECASE)


def customer_text(transcript: NormalizedTranscript) -> str:
    """Customer turns only, one per line, so phrases never match across turns."""
    return "\n".join(t.text for t in transcript.turns if t.role == "customer")


class KeywordLabelScorer:
    def score(
        self, transcript: NormalizedTranscript, labels: Sequence[str]
    ) -> dict[str, LabelScore]:
        text = customer_text(transcript)
        scores = {}
        for name in labels:
            hits = len(label_pattern(name).findall(text))
            scores[name] = LabelScore(raw_score=hits, returned_score=hits_to_score(hits))
        return scores
