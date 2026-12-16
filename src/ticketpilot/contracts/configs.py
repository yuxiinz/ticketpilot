"""Versioned YAML configs read by serving and training (docs/interfaces.md §2)."""

from pathlib import Path
from typing import Annotated, Literal, Self, TypeVar

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Probability = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LabelDefinition(_Config):
    intents: list[NonBlank]  # ids from configs/taxonomy.yaml; empty until B4
    description: str | None = None  # name-only labels are the default case


class LabelMapping(_Config):
    """`configs/label_mapping.yaml`: business label ↔ internal intents."""

    version: int = Field(ge=0)
    account_labels: dict[NonBlank, LabelDefinition] = Field(min_length=1)


class PriorityRule(_Config):
    choice: NonBlank
    phrases: list[NonBlank] = Field(min_length=1)


class PriorityRules(_Config):
    """`configs/priority_rules.yaml`: ordered heuristic rules; the first match wins."""

    version: int = Field(ge=0)
    default: NonBlank
    confidence: Probability
    rules: list[PriorityRule]


class ExactDuplicate(_Config):
    method: Literal["exact_sha256"]  # SHA-256 of the normalized (masked, collapsed) text


class LeaderJaccard(_Config):
    """Leader clustering: each item joins the first earlier leader within the threshold."""

    method: Literal["leader_jaccard"]
    threshold: float = Field(gt=0.0, le=1.0, allow_inf_nan=False)  # on `text.word_set`
    order_salt: NonBlank  # leaders are visited in SHA-256(salt:id) order


class MinHashLsh(_Config):
    """MinHash over `text.word_set`, cut into LSH bands; one fingerprint per band."""

    method: Literal["minhash_lsh"]
    num_perm: int = Field(ge=1)
    bands: int = Field(ge=1)
    seed: int

    @model_validator(mode="after")
    def _bands_divide_permutations(self) -> Self:
        if self.num_perm % self.bands:
            raise ValueError(f"bands ({self.bands}) must divide num_perm ({self.num_perm})")
        return self

    @property
    def rows(self) -> int:
        return self.num_perm // self.bands


class LeakageConfig(_Config):
    """`configs/leakage.yaml`: duplicate algorithms and thresholds, fixed before test text.

    Embedding settings (audit encoder revision, similarity threshold) are added by C1.
    """

    version: int = Field(ge=1)
    preprocessing_version: int = Field(ge=1)  # must equal ticketpilot.text.PREPROCESSING_VERSION
    exact: ExactDuplicate
    bitext_near_duplicate: LeaderJaccard
    minhash: MinHashLsh
    # B1's rule: non-protected items that share a cluster with a protected item are excluded;
    # every other conflict fails the job.
    conflict_policy: Literal["exclude_non_protected"]


_SPLITS = ("train", "dev", "test")


class BitextConfig(_Config):
    """`configs/bitext.yaml`: the Bitext source and its split rules (data.md §5)."""

    version: int = Field(ge=1)
    source: NonBlank  # repository-relative path of the raw CSV (a protected raw source)
    split_salt: NonBlank  # clusters are ordered by SHA-256(salt:cluster) within each intent
    fractions: dict[str, Probability]
    unseen_intents: list[NonBlank] = Field(min_length=1)

    @field_validator("fractions")
    @classmethod
    def _fractions_cover_the_splits(cls, fractions: dict[str, float]) -> dict[str, float]:
        if set(fractions) != set(_SPLITS):
            raise ValueError(f"fractions must name exactly {list(_SPLITS)}")
        if any(value <= 0 for value in fractions.values()):
            raise ValueError("every split fraction must be positive")
        if abs(sum(fractions.values()) - 1.0) > 1e-9:
            raise ValueError("split fractions must sum to 1")
        return fractions

    @field_validator("unseen_intents")
    @classmethod
    def _unique(cls, intents: list[str]) -> list[str]:
        if len(set(intents)) != len(intents):
            raise ValueError("unseen intents must be unique")
        return intents


ConfigT = TypeVar("ConfigT", bound=BaseModel)


class ServingSettings(BaseModel):
    """`tp-api` settings, read from the environment by `serving.api.settings_from_env`."""

    model_config = ConfigDict(frozen=True)

    api_token: str  # the S1 bearer token (CAPTAIN_OPENROUTER_API_KEY in Chatwoot)
    label_mapping_path: Path
    priority_rules_path: Path

    @field_validator("api_token")
    @classmethod
    def _token_not_empty(cls, token: str) -> str:
        if not token.strip():
            raise ValueError("api_token must not be empty")
        return token


def load_yaml_config(path: Path, model: type[ConfigT]) -> ConfigT:
    """Read a YAML file and validate it; raise on a missing file or an invalid config."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping at the top level")
    return model.model_validate(data)
