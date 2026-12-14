"""No token strings in the repository (A2; AGENTS.md "Never")."""

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

# Shapes of credentials that must never be committed. Placeholders such as `Bearer <redacted>`
# or `Bearer {SECRET}` do not match.
SECRET_PATTERNS = {
    "bearer token": re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    "API key (sk-...)": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
SECRET_ENV_NAME = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD)", re.IGNORECASE)
MIN_SECRET_LENGTH = 8


def committable_text(committable_paths: list[str]) -> dict[str, str]:
    texts: dict[str, str] = {}
    for path in committable_paths:
        try:
            texts[path] = (REPO_ROOT / path).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # binary files are covered by the repository-hygiene test
    return texts


def test_no_credential_shapes_are_committable(committable_paths: list[str]) -> None:
    offenders = [
        f"{path}: {kind}"
        for path, text in committable_text(committable_paths).items()
        for kind, pattern in SECRET_PATTERNS.items()
        if pattern.search(text)
    ]
    assert not offenders


# Test credentials are assembled at runtime so this file passes its own scan.
@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer " + "abcdefgh" * 2,
        "token = ghp_" + "a" * 36,
        "OPENAI_API_KEY=sk-" + "b" * 32,
        "-----BEGIN RSA PRIVATE " + "KEY-----",
    ],
)
def test_secret_patterns_detect_credentials(text: str) -> None:
    assert any(p.search(text) for p in SECRET_PATTERNS.values())


@pytest.mark.parametrize("text", ["Bearer <redacted>", 'f"Bearer {SECRET}"', "a bearer of news"])
def test_secret_patterns_ignore_placeholders(text: str) -> None:
    assert not any(p.search(text) for p in SECRET_PATTERNS.values())


def local_secret_values() -> set[str]:
    """Secrets that exist on this machine only: recorded bearer tokens and .env secret values."""
    values: set[str] = set()
    for log in REPO_ROOT.glob("spikes/**/logs/*.jsonl"):
        for line in log.read_text(encoding="utf-8").splitlines():
            auth = json.loads(line).get("headers", {}).get("authorization", "")
            values.add(auth.removeprefix("Bearer ").strip())
    for env in [*REPO_ROOT.glob("spikes/**/.env"), *REPO_ROOT.glob("infra/**/.env")]:
        for line in env.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.partition("=")
            if sep and SECRET_ENV_NAME.search(name) and not name.lstrip().startswith("#"):
                values.add(value.strip().strip("\"'"))
    return {v for v in values if len(v) >= MIN_SECRET_LENGTH}


def test_local_secrets_are_not_committable(committable_paths: list[str]) -> None:
    secrets = local_secret_values()
    if not secrets:
        pytest.skip("no local spike logs or .env files on this machine")
    offenders = [
        path
        for path, text in committable_text(committable_paths).items()
        if any(secret in text for secret in secrets)
    ]
    assert not offenders, "a local secret value appears in a committable file"
