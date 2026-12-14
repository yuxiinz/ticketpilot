"""Versioned YAML configs read by serving and training (docs/interfaces.md §2)."""

from pathlib import Path
from typing import Annotated, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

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
