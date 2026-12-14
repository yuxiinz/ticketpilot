"""Shared test fixtures: repository files and redacted Chatwoot recordings."""

import json
import shutil
import socket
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


# --- No external network in tests: hosted LLM APIs are never called from tests ------------------

_LOOPBACK = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "::"}


def _host(value: object) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


@pytest.fixture(autouse=True)
def _block_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse DNS lookups and connections to anything but loopback; tests must use fakes."""
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect

    def refuse(host: str) -> RuntimeError:
        return RuntimeError(
            f"external network blocked in tests: {host!r}. Use a fake or recorded fixture; "
            "hosted LLM APIs are never called from tests."
        )

    def guarded_getaddrinfo(host: object, *args: object, **kwargs: object) -> object:
        if host is not None and _host(host) not in _LOOPBACK:
            raise refuse(_host(host))
        return real_getaddrinfo(host, *args, **kwargs)  # type: ignore[arg-type]

    def guarded_connect(self: socket.socket, address: object) -> None:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            host = _host(address[0])  # type: ignore[index]
            if host not in _LOOPBACK:
                raise refuse(host)
        real_connect(self, address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
