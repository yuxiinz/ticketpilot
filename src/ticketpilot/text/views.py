"""Model input views over a normalized transcript (interfaces.md §1)."""

from collections.abc import Callable
from enum import StrEnum

from ticketpilot.contracts.text import NormalizedTranscript, Turn
from ticketpilot.text.normalize import render_turns

TokenCounter = Callable[[str], int]


class InputView(StrEnum):
    # v1 has one view. `latest_turn` is added in phase 2 (E11), not before.
    FULL_TRUNCATED = "full_truncated"


def count_words(text: str) -> int:
    """Default length unit: whitespace-separated words. Encoders pass their tokenizer's count."""
    return len(text.split())


def input_view(
    transcript: NormalizedTranscript,
    view: InputView | str,
    max_length: int,
    count_tokens: TokenCounter = count_words,
) -> str:
    """Render the model input for `view`, at most `max_length` units long."""
    try:
        view = InputView(view)
    except ValueError:
        supported = [v.value for v in InputView]
        raise ValueError(f"unknown input view {view!r}; v1 supports {supported}") from None
    if max_length <= 0:
        raise ValueError("max_length must be positive")
    return _full_truncated(transcript.turns, max_length, count_tokens)


def _full_truncated(turns: list[Turn], max_length: int, count_tokens: TokenCounter) -> str:
    """Keep the most recent whole turns that fit; if the newest alone does not, keep its start."""
    if not turns:
        return ""
    kept: list[Turn] = []
    for turn in reversed(turns):
        if count_tokens(render_turns([turn, *kept])) > max_length:
            break
        kept.insert(0, turn)
    if kept:
        return render_turns(kept)
    return _cut_turn(turns[-1], max_length, count_tokens)


def _cut_turn(turn: Turn, max_length: int, count_tokens: TokenCounter) -> str:
    """Longest word prefix of `turn` that fits, found by binary search over the word count."""
    words = turn.text.split(" ")
    low, high = 0, len(words)
    while low < high:
        mid = (low + high + 1) // 2
        candidate = render_turns([Turn(role=turn.role, text=" ".join(words[:mid]))])
        if count_tokens(candidate) <= max_length:
            low = mid
        else:
            high = mid - 1
    if low == 0:
        return ""  # not even the role prefix fits
    return render_turns([Turn(role=turn.role, text=" ".join(words[:low]))])
