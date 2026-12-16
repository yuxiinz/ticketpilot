"""Transcript normalization: window, PII masks, whitespace and hashes (interfaces.md §1)."""

import hashlib
import json
import re
from collections.abc import Sequence

from ticketpilot.contracts.text import NormalizedTranscript, Turn

MAX_TURNS = 20  # Chatwoot sends at most the 20 latest public messages
KEY_TURNS = 3  # one opening message ("hi") would collide across conversations

URL, EMAIL, HANDLE, PHONE, NUMBER = "[URL]", "[EMAIL]", "[HANDLE]", "[PHONE]", "[NUMBER]"
ENTITY = "[ENTITY]"  # every other Bitext placeholder ({{Person Name}}, {{Account Type}}, ...)
MASK_TOKENS = (URL, EMAIL, HANDLE, PHONE, NUMBER, ENTITY)

_URL_RE = re.compile(r"(?:https?://|www\.)\S+?(?=[.,!?;:)\]]*(?:\s|$))", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_HANDLE_RE = re.compile(r"(?<![\w@])@\w+")
# Candidate phone numbers; accepted only with 9-15 digits and a "+" or a separator (see below).
_PHONE_RE = re.compile(r"(?<![\w+])\+?\(?\d[\d\s().-]{6,}\d(?!\w)")
_NUMBER_RE = re.compile(r"(?<!\w)\d+(?:[.,]\d+)*(?!\w)")
_WHITESPACE_RE = re.compile(r"\s+")
_PLACEHOLDER_RE = re.compile(r"\{\{([^{}]+)\}\}")
_WORD_RE = re.compile(r"\[[a-z]+\]|\w+")

# Bitext `{{...}}` placeholders that stand for PII map to the same masks. Rules are checked in
# order on the placeholder name. All others become [ENTITY], so no Bitext-only token remains (B3).
_PLACEHOLDER_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"e-?mail", re.IGNORECASE), EMAIL),
    (re.compile(r"\burl\b|website", re.IGNORECASE), URL),
    (re.compile(r"phone|hotline|helpline|toll-free|contact number", re.IGNORECASE), PHONE),
    (re.compile(r"number|amount|\bid\b", re.IGNORECASE), NUMBER),
)


def _placeholder_mask(match: re.Match[str]) -> str:
    name = match.group(1)
    for pattern, mask in _PLACEHOLDER_RULES:
        if pattern.search(name):
            return mask
    return ENTITY


def _phone_mask(match: re.Match[str]) -> str:
    candidate = match.group(0)
    digits = sum(c.isdigit() for c in candidate)
    has_separator = re.search(r"\d[\s().-]+\d", candidate) is not None
    if 9 <= digits <= 15 and (candidate.startswith("+") or has_separator):
        return PHONE
    return candidate  # left for the number mask


def mask_pii(text: str) -> str:
    """Replace URLs, e-mails, handles, phone numbers and numbers with mask tokens."""
    text = _PLACEHOLDER_RE.sub(_placeholder_mask, text)
    text = _URL_RE.sub(URL, text)
    text = _EMAIL_RE.sub(EMAIL, text)
    text = _HANDLE_RE.sub(HANDLE, text)
    text = _PHONE_RE.sub(_phone_mask, text)
    return _NUMBER_RE.sub(NUMBER, text)


def collapse_whitespace(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def word_set(text: str) -> frozenset[str]:
    """Lowercase words and mask tokens of normalized text: the unit of near-duplicate checks."""
    return frozenset(_WORD_RE.findall(text.lower()))


def _sha256_of_turns(turns: Sequence[Turn]) -> str:
    """Hash of exact, unmasked turns; JSON keeps roles and turn boundaries unambiguous."""
    canonical = json.dumps(
        [[t.role, t.text] for t in turns], ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def render_turns(turns: Sequence[Turn]) -> str:
    return "".join(f"{t.role}: {t.text}\n" for t in turns)


def normalize_transcript(messages: Sequence[Turn]) -> NormalizedTranscript:
    """Window to the latest 20 messages, mask and collapse whitespace, and compute both hashes."""
    window = list(messages[-MAX_TURNS:])
    clean = [Turn(role=t.role, text=collapse_whitespace(mask_pii(t.text))) for t in window]
    return NormalizedTranscript(
        turns=clean,
        text=render_turns(clean),
        raw_hash=_sha256_of_turns(window),
        conversation_key=_sha256_of_turns(window[:KEY_TURNS]),
    )
