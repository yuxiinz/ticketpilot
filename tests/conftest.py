"""Shared test fixtures: repository files and redacted Chatwoot recordings."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CHATWOOT_FIXTURES = REPO_ROOT / "tests" / "fixtures" / "chatwoot"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@pytest.fixture(scope="session")
def s1_records() -> list[dict[str, Any]]:
    """Every redacted S1 request recorded in Spike 1, in recording order."""
    return read_jsonl(CHATWOOT_FIXTURES / "s1_requests.jsonl")


@pytest.fixture(scope="session")
def committable_paths() -> list[str]:
    """Tracked files plus untracked files that `git add -A` would pick up (repo-relative)."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    )
    paths = [p for p in result.stdout.decode("utf-8").split("\0") if p]
    return [p for p in paths if (REPO_ROOT / p).is_file()]
