"""Data, spike logs, model weights and secrets never enter git (AGENTS.md "Never")."""

from pathlib import PurePosixPath

import pytest

FORBIDDEN_DIRS = ("data", "mlruns", "artifacts")
FORBIDDEN_SUFFIXES = (".parquet", ".onnx", ".safetensors", ".pt", ".bin")
ALLOWED_ENV_FILES = (".env.example",)


def forbidden_reason(path: str) -> str | None:
    """Return why a repository-relative path must not be committed, or None if it may be."""
    p = PurePosixPath(path)
    if p.parts[0] in FORBIDDEN_DIRS:
        return f"{p.parts[0]}/ is local-only"
    if p.parts[0] == "spikes" and "logs" in p.parts[1:-1]:
        return "raw spike recordings may contain tokens"
    if p.suffix in FORBIDDEN_SUFFIXES:
        return "data or model weights"
    if (p.name == ".env" or p.name.endswith(".env")) and p.name not in ALLOWED_ENV_FILES:
        return "environment file"
    if len(p.parts) == 1 and p.suffix == ".pdf":
        return "reference PDFs at the root are not redistributed"
    return None


@pytest.mark.parametrize(
    "path",
    [
        "data/raw/twitter/sample.csv",
        "mlruns/0/meta.yaml",
        "artifacts/bundle/model.onnx",
        "spikes/s1-integration/stub/logs/requests.jsonl",
        "spikes/s1-integration/.env",
        "infra/chatwoot.env",
        "src/ticketpilot/triage/weights.safetensors",
        "10-deployment.pdf",
    ],
)
def test_forbidden_paths_are_detected(path: str) -> None:
    assert forbidden_reason(path) is not None


@pytest.mark.parametrize(
    "path",
    [
        "tests/fixtures/chatwoot/MANIFEST",
        "infra/.env.example",
        "spikes/s1-integration/RESULTS.md",
        "docs/data.md",
        "src/ticketpilot/etl/README.md",
    ],
)
def test_allowed_paths_pass(path: str) -> None:
    assert forbidden_reason(path) is None


def test_no_forbidden_files_are_committable(committable_paths: list[str]) -> None:
    offenders = {path: reason for path in committable_paths if (reason := forbidden_reason(path))}
    assert not offenders, f"check .gitignore: {offenders}"
