"""Shared text preprocessing for training and serving. See README.md."""

from ticketpilot.text.normalize import (
    KEY_TURNS,
    MASK_TOKENS,
    MAX_TURNS,
    collapse_whitespace,
    mask_pii,
    normalize_transcript,
    word_set,
)
from ticketpilot.text.views import InputView, count_words, input_view

# Bump whenever the output for the same input changes (masks, window, hashes or views); it is
# recorded in every inference bundle so training and serving stay on the same preprocessing.
PREPROCESSING_VERSION = 2  # v2 (B3): other Bitext placeholders become [ENTITY]

__all__ = [
    "KEY_TURNS",
    "MASK_TOKENS",
    "MAX_TURNS",
    "PREPROCESSING_VERSION",
    "InputView",
    "collapse_whitespace",
    "count_words",
    "input_view",
    "mask_pii",
    "normalize_transcript",
    "word_set",
]
