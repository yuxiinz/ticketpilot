"""Keyword baseline over label names (phase 0, architecture §4)."""

from ticketpilot.contracts.text import NormalizedTranscript, Turn
from ticketpilot.text import normalize_transcript
from ticketpilot.triage.keyword import KeywordLabelScorer, hits_to_score


def transcript(*texts: str) -> NormalizedTranscript:
    return normalize_transcript(
        [Turn(role="customer" if i % 2 == 0 else "agent", text=t) for i, t in enumerate(texts)]
    )


def test_score_transform_puts_one_hit_at_the_display_cutoff() -> None:
    assert hits_to_score(0) == 0.0
    assert hits_to_score(1) == 0.5
    assert hits_to_score(2) > hits_to_score(1)
    assert hits_to_score(100) < 1.0


def test_label_name_in_customer_turns_scores() -> None:
    scores = KeywordLabelScorer().score(
        transcript("I was charged twice, I want a refund"), ["refund", "billing"]
    )
    assert scores["refund"].raw_score == 1
    assert scores["refund"].returned_score == 0.5
    assert scores["billing"].returned_score == 0.0


def test_matching_is_case_insensitive_whole_word_with_plurals() -> None:
    scorer = KeywordLabelScorer()
    assert scorer.score(transcript("REFUNDS please"), ["refund"])["refund"].raw_score == 1
    assert scorer.score(transcript("my orders"), ["order"])["order"].raw_score == 1
    assert scorer.score(transcript("disorder"), ["order"])["order"].raw_score == 0
    assert scorer.score(transcript("reordering"), ["order"])["order"].raw_score == 0


def test_multi_word_label_names_match_as_phrases() -> None:
    scorer = KeywordLabelScorer()
    text = transcript("is this product availability info right?")
    for name in ("product_availability", "product-availability", "Product Availability"):
        assert scorer.score(text, [name])[name].raw_score == 1
    assert (
        scorer.score(transcript("product is gone"), ["product_availability"])[
            "product_availability"
        ].raw_score
        == 0
    )


def test_agent_turns_are_ignored() -> None:
    scores = KeywordLabelScorer().score(transcript("hello", "do you want a refund?"), ["refund"])
    assert scores["refund"].raw_score == 0


def test_hits_are_counted_across_customer_turns() -> None:
    scores = KeywordLabelScorer().score(
        transcript("refund now", "ok", "still no refund, refund!"), ["refund"]
    )
    assert scores["refund"].raw_score == 3
    assert scores["refund"].returned_score == 0.75


def test_only_requested_labels_are_returned() -> None:
    scores = KeywordLabelScorer().score(transcript("refund"), ["billing"])
    assert list(scores) == ["billing"]
