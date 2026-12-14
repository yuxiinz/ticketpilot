"""Input views (interfaces.md §1, task A3): v1 implements `full_truncated` only."""

import pytest

from ticketpilot.contracts.text import NormalizedTranscript, Turn
from ticketpilot.text import InputView, count_words, input_view, normalize_transcript


def transcript(*texts: str) -> NormalizedTranscript:
    return normalize_transcript(
        [Turn(role="customer" if i % 2 == 0 else "agent", text=t) for i, t in enumerate(texts)]
    )


def test_everything_fits() -> None:
    t = transcript("my order is late", "sorry, which order?", "order 1043")
    assert input_view(t, InputView.FULL_TRUNCATED, max_length=100) == t.text


def test_keeps_the_most_recent_turns_that_fit() -> None:
    t = transcript("one two three four", "five six", "seven eight")
    # "agent: five six\n" = 3 words, "customer: seven eight\n" = 3 words
    view = input_view(t, InputView.FULL_TRUNCATED, max_length=6)
    assert view == "agent: five six\ncustomer: seven eight\n"


def test_result_is_a_suffix_of_whole_turns() -> None:
    t = transcript(*[f"turn {i} has some words" for i in range(12)])
    for max_length in range(6, 80, 7):
        view = input_view(t, InputView.FULL_TRUNCATED, max_length=max_length)
        assert t.text.endswith(view)
        assert count_words(view) <= max_length


def test_newest_turn_longer_than_budget_is_cut_to_its_first_words() -> None:
    t = transcript("earlier turn", "a b c d e f g h")
    view = input_view(t, InputView.FULL_TRUNCATED, max_length=4)
    assert view == "agent: a b c\n"


def test_custom_token_counter_is_used() -> None:
    t = transcript("abcdef", "ghij")

    def count_chars(text: str) -> int:
        return len(text.replace(" ", "").replace("\n", ""))

    view = input_view(t, InputView.FULL_TRUNCATED, max_length=12, count_tokens=count_chars)
    assert view == "agent: ghij\n"  # "agent:ghij" = 10 chars; adding the customer turn exceeds 12


def test_view_is_accepted_by_value() -> None:
    t = transcript("hi")
    assert input_view(t, "full_truncated", max_length=10) == t.text


def test_unknown_view_is_rejected() -> None:
    with pytest.raises(ValueError, match="latest_turn"):
        input_view(transcript("hi"), "latest_turn", max_length=10)


def test_empty_transcript_gives_empty_view() -> None:
    assert input_view(transcript(), InputView.FULL_TRUNCATED, max_length=10) == ""


@pytest.mark.parametrize("max_length", [0, -1])
def test_max_length_must_be_positive(max_length: int) -> None:
    with pytest.raises(ValueError, match="max_length"):
        input_view(transcript("hi"), InputView.FULL_TRUNCATED, max_length=max_length)
