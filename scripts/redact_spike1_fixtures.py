"""Copy Spike 1 S1 recordings into tests/fixtures/chatwoot/ with tokens removed (task A2).

The raw log contains bearer tokens and is never committed. This script reads it only after
checking its SHA-256 against the value frozen in spikes/s1-integration/RESULTS.md, keeps an
allowlist of headers, replaces the bearer token, refuses to write if any recorded secret still
appears in the output, and pins every fixture file by SHA-256 in MANIFEST.

Only `/v1/systemone` (S1) is copied. Webhook fixtures come from the raw-body recordings of S1b.

Usage:
    uv run python -m scripts.redact_spike1_fixtures           # write fixtures
    uv run python -m scripts.redact_spike1_fixtures --check   # compare, write nothing
"""

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_LOG = REPO_ROOT / "spikes" / "s1-integration" / "stub" / "logs" / "requests.jsonl"
SOURCE_SHA256 = "d93cd2bf56a8d8e4133a898d52335a712bf5795c5ffa46658a7935eb60a92c15"
OUT_DIR = REPO_ROOT / "tests" / "fixtures" / "chatwoot"

INCLUDED_PATHS = ("/v1/systemone",)
KEPT_HEADERS = ("content-type", "user-agent")
REDACTED_BEARER = "Bearer <redacted>"
S1_FIXTURE = "s1_requests.jsonl"
MIN_SECRET_LENGTH = 8


def secret_values(records: Iterable[dict[str, Any]]) -> set[str]:
    """Bearer tokens seen anywhere in the recordings."""
    secrets = set()
    for record in records:
        auth = record.get("headers", {}).get("authorization", "")
        token = auth.removeprefix("Bearer ").strip()
        if len(token) >= MIN_SECRET_LENGTH:
            secrets.add(token)
    return secrets


def redact_record(record: dict[str, Any], source_line: int, secrets: set[str]) -> dict[str, Any]:
    """Return the fixture form of one recording; raise if a secret would survive."""
    headers = {k: v for k, v in record["headers"].items() if k.lower() in KEPT_HEADERS}
    if "authorization" in record["headers"]:
        headers = {"authorization": REDACTED_BEARER, **headers}
    redacted = {
        "source_line": source_line,
        "recorded_at": record["ts"],
        "method": record["method"],
        "path": record["path"],
        "headers": headers,
        "body": record["body"],
    }
    serialized = json.dumps(redacted, ensure_ascii=False)
    if any(secret in serialized for secret in secrets):
        raise ValueError(f"line {source_line}: a recorded secret survives redaction")
    return redacted


def build_fixtures(log_path: Path) -> dict[str, bytes]:
    """Fixture file name → exact bytes, including MANIFEST."""
    raw = log_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != SOURCE_SHA256:
        raise ValueError(f"{log_path}: SHA-256 {digest} does not match the frozen Spike 1 log")
    records = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
    secrets = secret_values(records)
    lines = [
        json.dumps(redact_record(record, n, secrets), ensure_ascii=False) + "\n"
        for n, record in enumerate(records, start=1)
        if record["path"] in INCLUDED_PATHS
    ]
    files = {S1_FIXTURE: "".join(lines).encode("utf-8")}
    manifest = "".join(
        f"{hashlib.sha256(content).hexdigest()}  {name}\n"
        for name, content in sorted(files.items())
    )
    return {**files, "MANIFEST": manifest.encode("utf-8")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", type=Path, default=SOURCE_LOG)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--check", action="store_true", help="compare only; exit 1 on drift")
    args = parser.parse_args(argv)

    fixtures = build_fixtures(args.log)
    drift = [
        n
        for n, c in fixtures.items()
        if not (args.out / n).is_file() or (args.out / n).read_bytes() != c
    ]
    if args.check:
        for name in drift:
            print(f"out of date: {name}", file=sys.stderr)
        return 1 if drift else 0
    args.out.mkdir(parents=True, exist_ok=True)
    for name, content in fixtures.items():
        (args.out / name).write_bytes(content)
        print(f"wrote {args.out / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
