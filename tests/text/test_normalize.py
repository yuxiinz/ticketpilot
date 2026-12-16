"""Transcript normalization, masking and hashes (interfaces.md §1, task A3)."""

import re
from typing import Any

import pytest
from pydantic import ValidationError

from ticketpilot.contracts.systemone import SystemOneRequest
from ticketpilot.contracts.text import NormalizedTranscript, Turn
from ticketpilot.text import (
    MASK_TOKENS,
    MAX_TURNS,
    PREPROCESSING_VERSION,
    mask_pii,
    normalize_transcript,
    word_set,
)

HEX64 = re.compile(r"[0-9a-f]{64}")


def turns(*texts: str) -> list[Turn]:
    """Alternate customer/agent turns, starting with the customer."""
    return [Turn(role="customer" if i % 2 == 0 else "agent", text=t) for i, t in enumerate(texts)]


# --- Masking ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "masked"),
    [
        ("see https://t.co/znUu1VJn9r", "see [URL]"),
        ("try https://t.co/EqisDMwZAT? thanks", "try [URL]? thanks"),
        ("go to www.example.com/help.", "go to [URL]."),
        ("mail me at jane.doe+tp@mail.example.co.uk", "mail me at [EMAIL]"),
        ("@AppleSupport my phone", "[HANDLE] my phone"),
        ("@105836 have you tried", "[HANDLE] have you tried"),
        ("call 03331 031 031 option 1", "call [PHONE] option [NUMBER]"),
        ("call +1 (800) 555-1234 now", "call [PHONE] now"),
        ("order 1043 was charged twice", "order [NUMBER] was charged twice"),
        ("version 8.4.22.857 on 60% battery", "version [NUMBER] on [NUMBER]% battery"),
        ("4G and iPhone8 stay", "4G and iPhone8 stay"),
    ],
)
def test_mask_pii(raw: str, masked: str) -> None:
    assert mask_pii(raw) == masked


def test_email_is_not_split_into_a_handle() -> None:
    assert mask_pii("a.b@example.com") == "[EMAIL]"


def test_short_digit_groups_are_numbers_not_phones() -> None:
    assert mask_pii("refund of 45 on 2 items") == "refund of [NUMBER] on [NUMBER] items"


@pytest.mark.parametrize(
    ("raw", "masked"),
    [
        ("where is order {{Order Number}}", "where is order [NUMBER]"),
        ("refund {{Currency Symbol}}{{Refund Amount}}", "refund [ENTITY][NUMBER]"),
        ("call {{Customer Support Phone Number}}", "call [PHONE]"),
        ("visit {{Website URL}}", "visit [URL]"),
        ("write to {{Customer Support Email}}", "write to [EMAIL]"),
        ("my id is {{Account ID}}", "my id is [NUMBER]"),
        # every other placeholder becomes one generic mask (B3), so no Bitext-only token remains
        ("I am {{Person Name}}", "I am [ENTITY]"),
        ("use {{Forgot PIN Code}}", "use [ENTITY]"),
    ],
)
def test_bitext_placeholders_map_to_the_same_masks(raw: str, masked: str) -> None:
    assert mask_pii(raw) == masked


def test_no_placeholder_survives_masking() -> None:
    masked = mask_pii("{{Salutation}} {{Client First Name}}, your {{Account Type}} plan")
    assert "{{" not in masked
    assert masked == "[ENTITY] [ENTITY], your [ENTITY] plan"


def test_word_set_lowercases_words_and_keeps_mask_tokens() -> None:
    assert word_set("Cancel ORDER [NUMBER], cancel it!") == frozenset(
        {"cancel", "order", "[number]", "it"}
    )
    assert word_set("") == frozenset()


def test_preprocessing_version_was_bumped_for_the_entity_mask() -> None:
    assert PREPROCESSING_VERSION == 2
    assert "[ENTITY]" in MASK_TOKENS


# --- Normalized transcript --------------------------------------------------------------------


def test_text_format_collapses_whitespace_and_masks() -> None:
    result = normalize_transcript(
        turns("I was charged\ttwice  for\n\norder 1043 ", " Sorry! DM @105836 ")
    )
    assert (
        result.text
        == "customer: I was charged twice for order [NUMBER]\nagent: Sorry! DM [HANDLE]\n"
    )
    assert [t.text for t in result.turns] == [
        "I was charged twice for order [NUMBER]",
        "Sorry! DM [HANDLE]",
    ]
    assert [t.role for t in result.turns] == ["customer", "agent"]


def test_hashes_are_sha256_hex() -> None:
    result = normalize_transcript(turns("hi"))
    assert HEX64.fullmatch(result.raw_hash)
    assert HEX64.fullmatch(result.conversation_key)


def test_empty_transcript_is_allowed() -> None:
    result = normalize_transcript([])
    assert result.turns == []
    assert result.text == ""


def test_masking_collision_keeps_distinct_raw_hashes() -> None:
    a = normalize_transcript(turns("my email is ann@example.com, order 1043"))
    b = normalize_transcript(turns("my email is bob@example.org, order 2088"))
    assert a.text == b.text
    assert a.raw_hash != b.raw_hash
    assert a.conversation_key != b.conversation_key


def test_raw_hash_is_deterministic() -> None:
    assert (
        normalize_transcript(turns("a", "b")).raw_hash
        == normalize_transcript(turns("a", "b")).raw_hash
    )


def test_raw_hash_covers_roles_and_turn_boundaries() -> None:
    base = normalize_transcript(turns("a b"))
    split = normalize_transcript([Turn(role="customer", text="a"), Turn(role="customer", text="b")])
    agent = normalize_transcript([Turn(role="agent", text="a b")])
    assert len({base.raw_hash, split.raw_hash, agent.raw_hash}) == 3


def test_raw_hash_is_over_exact_unmasked_text() -> None:
    # Whitespace is part of the raw text; S1b T9 checks whether S4 rebuilds it exactly.
    assert (
        normalize_transcript(turns("a  b")).raw_hash != normalize_transcript(turns("a b")).raw_hash
    )


# --- conversation_key and the 20-message window -----------------------------------------------


def test_conversation_key_uses_first_three_messages() -> None:
    a = normalize_transcript(turns("hi", "hello, how can we help?", "my order 1043 is late", "x"))
    b = normalize_transcript(
        turns("hi", "hello, how can we help?", "my order 1043 is late", "y", "z")
    )
    assert a.conversation_key == b.conversation_key
    assert a.raw_hash != b.raw_hash


def test_same_opening_message_does_not_collide() -> None:
    a = normalize_transcript(turns("hi", "hello!", "refund please"))
    b = normalize_transcript(turns("hi", "hello!", "where is my parcel"))
    assert a.conversation_key != b.conversation_key


def test_conversation_key_with_fewer_than_three_messages() -> None:
    one = normalize_transcript(turns("hi"))
    two = normalize_transcript(turns("hi", "hello"))
    assert one.conversation_key != two.conversation_key
    assert two.conversation_key == normalize_transcript(turns("hi", "hello")).conversation_key


def test_window_keeps_the_latest_twenty_messages() -> None:
    texts = [f"message {chr(ord('a') + i)}" for i in range(25)]
    result = normalize_transcript(turns(*texts))
    assert MAX_TURNS == 20
    assert len(result.turns) == 20
    assert result.turns[0].text == "message f"
    assert result.turns[-1].text == "message y"
    assert result.text.count("\n") == 20
    assert "message e" not in result.text


def test_window_hashes_match_a_transcript_of_only_the_window() -> None:
    all_turns = turns(*[f"message {i}" for i in range(25)])
    windowed = normalize_transcript(all_turns)
    direct = normalize_transcript(all_turns[5:])
    assert windowed == direct


def test_conversation_key_is_stable_only_up_to_twenty_messages() -> None:
    all_turns = turns(*[f"message {i}" for i in range(22)])
    keys = [normalize_transcript(all_turns[:n]).conversation_key for n in (3, 10, 20, 21, 22)]
    assert keys[0] == keys[1] == keys[2]
    assert keys[3] != keys[2]  # the window slid: the first message dropped out
    assert keys[4] != keys[3]


# --- Contract ---------------------------------------------------------------------------------


def test_turn_role_is_customer_or_agent() -> None:
    with pytest.raises(ValidationError):
        Turn(role="system", text="x")


def test_normalized_transcript_rejects_more_than_twenty_turns() -> None:
    with pytest.raises(ValidationError):
        NormalizedTranscript(
            turns=turns(*["x"] * 21), text="", raw_hash="0" * 64, conversation_key="0" * 64
        )


def test_normalized_transcript_rejects_malformed_hashes() -> None:
    with pytest.raises(ValidationError):
        NormalizedTranscript(turns=[], text="", raw_hash="abc", conversation_key="0" * 64)


# --- Recorded S1 transcripts ------------------------------------------------------------------


def test_recorded_s1_transcripts_normalize(s1_records: list[dict[str, Any]]) -> None:
    for record in s1_records:
        request = SystemOneRequest.model_validate(record["body"])
        messages = [Turn(role=m.sender, text=m.text) for m in request.state.conversation.messages]
        result = normalize_transcript(messages)
        assert len(result.turns) == min(len(messages), MAX_TURNS)
    first = SystemOneRequest.model_validate(s1_records[0]["body"]).state.conversation.messages
    result = normalize_transcript([Turn(role=m.sender, text=m.text) for m in first])
    assert result.text == "customer: I was charged twice for order [NUMBER], I want a refund\n"
