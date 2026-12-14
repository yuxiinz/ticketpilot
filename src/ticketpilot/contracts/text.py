"""Shared text preprocessing output (docs/interfaces.md §1)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

_SHA256 = r"^[0-9a-f]{64}$"


class Turn(BaseModel):
    """One transcript message. Chatwoot S1 calls the role `sender`; adapters convert."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["customer", "agent"]
    text: str


class NormalizedTranscript(BaseModel):
    """A decision-time transcript after windowing, masking and hashing."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # At most 20, chronological (Chatwoot's rule); whitespace-collapsed and PII-masked.
    turns: list[Turn] = Field(max_length=20)
    # "customer: ...\nagent: ...\n", built from `turns`.
    text: str
    # SHA-256 of the unmasked window: masking would merge different texts.
    raw_hash: str = Field(pattern=_SHA256)
    # SHA-256 of the first three unmasked messages of the window; stable while <= 20 messages.
    conversation_key: str = Field(pattern=_SHA256)
