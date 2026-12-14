"""Redacted Chatwoot fixtures are pinned and token-free; redaction is reproducible (A2)."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from scripts.redact_spike1_fixtures import (
    KEPT_HEADERS,
    REDACTED_BEARER,
    SOURCE_LOG,
    build_fixtures,
    redact_record,
    secret_values,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "chatwoot"
UNPINNED = {"MANIFEST", "README.md"}
FAKE_TOKEN = "s3cret-" + "token-value"  # assembled so the repository secret scan stays clean


def manifest_entries() -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in (FIXTURES / "MANIFEST").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        entries[name] = digest
    return entries


def test_manifest_pins_every_fixture_file() -> None:
    files = {p.name for p in FIXTURES.iterdir() if p.is_file()} - UNPINNED
    entries = manifest_entries()
    assert set(entries) == files
    for name, digest in entries.items():
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == digest, name


def test_fixture_headers_are_allowlisted_and_redacted(s1_records: list[dict[str, Any]]) -> None:
    for record in s1_records:
        headers = record["headers"]
        assert set(headers) <= {*KEPT_HEADERS, "authorization"}
        assert headers.get("authorization", REDACTED_BEARER) == REDACTED_BEARER


def recorded(**overrides: object) -> dict[str, Any]:
    record: dict[str, Any] = {
        "ts": 1.5,
        "method": "POST",
        "path": "/v1/systemone",
        "headers": {
            "authorization": f"Bearer {FAKE_TOKEN}",
            "content-type": "application/json",
            "user-agent": "Faraday v2.14.4",
            "x-forwarded-for": "10.0.0.7",
        },
        "body": {"model": "jev-latest"},
    }
    record.update(overrides)
    return record


def test_redact_record_replaces_token_and_drops_unknown_headers() -> None:
    record = recorded()
    redacted = redact_record(record, source_line=7, secrets=secret_values([record]))
    assert redacted == {
        "source_line": 7,
        "recorded_at": 1.5,
        "method": "POST",
        "path": "/v1/systemone",
        "headers": {
            "authorization": REDACTED_BEARER,
            "content-type": "application/json",
            "user-agent": "Faraday v2.14.4",
        },
        "body": {"model": "jev-latest"},
    }


def test_redact_record_refuses_a_token_inside_the_body() -> None:
    record = recorded(body={"model": "jev-latest", "note": FAKE_TOKEN})
    with pytest.raises(ValueError, match="secret"):
        redact_record(record, source_line=1, secrets=secret_values([record]))


def test_build_fixtures_refuses_an_unpinned_log(tmp_path: Path) -> None:
    log = tmp_path / "requests.jsonl"
    log.write_text(json.dumps(recorded()) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        build_fixtures(log)


@pytest.mark.skipif(not SOURCE_LOG.is_file(), reason="raw Spike 1 log is local-only")
def test_committed_fixtures_are_reproducible_from_the_raw_log() -> None:
    for name, content in build_fixtures(SOURCE_LOG).items():
        assert (FIXTURES / name).read_bytes() == content, name
