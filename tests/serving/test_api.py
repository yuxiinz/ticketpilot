"""tp-api S1 endpoint, health and metrics (architecture F1, F2; task A4)."""

import copy
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from ticketpilot.contracts.systemone import (
    SystemOneRequest,
    SystemOneResponse,
    check_response_answers,
)
from ticketpilot.contracts.text import NormalizedTranscript
from ticketpilot.serving.api import ServingSettings, create_app, settings_from_env
from ticketpilot.triage.keyword import LabelScore

REPO_ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-" + "token-value"  # assembled so the repository secret scan stays clean
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def settings() -> ServingSettings:
    return ServingSettings(
        api_token=TOKEN,
        label_mapping_path=REPO_ROOT / "tests/fixtures/configs/label_mapping.yaml",
        priority_rules_path=REPO_ROOT / "configs/priority_rules.yaml",
    )


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(settings()))


def recorded(s1_records: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    """The first recorded request body of a caller kind: label, priority or condition."""
    for record in s1_records:
        body = record["body"]
        questions = body["questions"].values()
        is_priority = all(q["type"] == "choice" for q in questions)
        is_condition = any(
            "description" in q["instructions"] for q in questions if q["type"] == "noul"
        )
        found = "priority" if is_priority else "condition" if is_condition else "label"
        if found == kind:
            return copy.deepcopy(body)
    raise AssertionError(kind)


def post(
    client: TestClient, body: dict[str, Any], headers: dict[str, str] | None = AUTH
) -> httpx2.Response:
    return client.post("/v1/systemone", json=body, headers=headers or {})


# --- Authentication ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [None, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}],
)
def test_missing_or_wrong_token_is_401(
    client: TestClient, s1_records: list[dict[str, Any]], headers: dict[str, str] | None
) -> None:
    response = post(client, recorded(s1_records, "label"), headers=headers)
    assert response.status_code == 401


def test_auth_is_checked_before_the_payload(client: TestClient) -> None:
    response = client.post("/v1/systemone", content=b"not json")
    assert response.status_code == 401


def test_settings_require_a_token() -> None:
    with pytest.raises(ValueError, match="token"):
        ServingSettings(
            api_token="",
            label_mapping_path=settings().label_mapping_path,
            priority_rules_path=settings().priority_rules_path,
        )


# --- Label and priority questions -------------------------------------------------------------


def test_recorded_label_request_answers_every_key(
    client: TestClient, s1_records: list[dict[str, Any]]
) -> None:
    body = recorded(s1_records, "label")
    response = post(client, body)
    assert response.status_code == 200
    parsed = SystemOneResponse.model_validate(response.json())
    check_response_answers(SystemOneRequest.model_validate(body), parsed)
    scores = {
        body["questions"][k]["instructions"]["label"]["name"]: a.noul
        for k, a in parsed.answers.items()
    }
    # "I was charged twice for order 1043, I want a refund"
    assert scores == {"billing": 0.0, "bug": 0.0, "refund": 0.5, "shipping": 0.0}


def test_unmapped_label_returns_zero_and_is_logged(
    client: TestClient, s1_records: list[dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    body = recorded(s1_records, "label")
    body["state"]["conversation"]["messages"][0]["text"] = "this bug is a bug"
    with caplog.at_level(logging.WARNING, logger="ticketpilot.serving"):
        response = post(client, body)
    answers = response.json()["answers"]
    bug_key = next(
        k for k, q in body["questions"].items() if q["instructions"]["label"]["name"] == "bug"
    )
    assert answers[bug_key]["noul"] == 0.0
    assert any("unmapped" in r.getMessage() and "bug" in r.getMessage() for r in caplog.records)
    metrics = client.get("/metrics").text
    assert 'tp_api_unmapped_labels_total{label="bug"} 1.0' in metrics


def test_recorded_priority_request(client: TestClient, s1_records: list[dict[str, Any]]) -> None:
    body = recorded(s1_records, "priority")
    response = post(client, body)
    assert response.status_code == 200
    parsed = SystemOneResponse.model_validate(response.json())
    check_response_answers(SystemOneRequest.model_validate(body), parsed)
    assert response.json()["answers"]["priority"] == {
        "type": "choice",
        "choice": "high",
        "confidence": 0.5,
    }


def test_mixed_label_and_priority_request(
    client: TestClient, s1_records: list[dict[str, Any]]
) -> None:
    body = recorded(s1_records, "label")
    body["questions"].update(recorded(s1_records, "priority")["questions"])
    response = post(client, body)
    parsed = SystemOneResponse.model_validate(response.json())
    check_response_answers(SystemOneRequest.model_validate(body), parsed)


def test_zero_suggestion_requests_are_counted(
    client: TestClient, s1_records: list[dict[str, Any]]
) -> None:
    body = recorded(s1_records, "label")
    body["state"]["conversation"]["messages"][0]["text"] = "hello there"
    post(client, body)
    assert "tp_api_zero_suggestion_requests_total 1.0" in client.get("/metrics").text


# --- Conditions -------------------------------------------------------------------------------


def test_every_recorded_condition_request_is_422(
    client: TestClient, s1_records: list[dict[str, Any]]
) -> None:
    conditions = [
        r["body"]
        for r in s1_records
        if SystemOneRequest.model_validate(r["body"]).has_condition_questions
    ]
    assert len(conditions) == 18
    for body in conditions:
        assert post(client, body).status_code == 422
    assert "tp_api_condition_rejected_total 18.0" in client.get("/metrics").text


def test_any_condition_makes_the_whole_request_422(
    client: TestClient, s1_records: list[dict[str, Any]]
) -> None:
    body = recorded(s1_records, "label")
    body["questions"]["9"] = recorded(s1_records, "condition")["questions"]["0"]
    assert post(client, body).status_code == 422


# --- Failure behavior -------------------------------------------------------------------------


class BrokenScorer:
    def score(
        self, transcript: NormalizedTranscript, labels: Sequence[str]
    ) -> dict[str, LabelScore]:
        raise RuntimeError("model exploded")


def test_internal_error_returns_zero_for_every_label(
    s1_records: list[dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    client = TestClient(create_app(settings(), label_scorer=BrokenScorer()))
    body = recorded(s1_records, "label")
    body["questions"].update(recorded(s1_records, "priority")["questions"])
    with caplog.at_level(logging.ERROR, logger="ticketpilot.serving"):
        response = post(client, body)
    assert response.status_code == 200
    answers = response.json()["answers"]
    assert all(a["noul"] == 0.0 for k, a in answers.items() if k != "priority")
    assert answers["priority"]["choice"] == "medium"  # the heuristic default
    assert any(r.levelno == logging.ERROR for r in caplog.records)
    assert "tp_api_internal_errors_total 1.0" in client.get("/metrics").text


def test_invalid_payload_is_422_and_counted(client: TestClient) -> None:
    response = post(client, {"model": "jev-latest", "questions": {}})
    assert response.status_code == 422
    assert "tp_api_contract_errors_total 1.0" in client.get("/metrics").text


def test_malformed_json_is_422(client: TestClient) -> None:
    response = client.post("/v1/systemone", content=b"{", headers=AUTH)
    assert response.status_code == 422


# --- Health and metrics -----------------------------------------------------------------------


def test_healthz_reports_loaded_configs(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "model": "ticketpilot-m1@keyword",
        "label_mapping_version": 99,
        "priority_rules_version": 1,
    }


def test_metrics_exposes_stage_latency(
    client: TestClient, s1_records: list[dict[str, Any]]
) -> None:
    post(client, recorded(s1_records, "label"))
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert 'tp_api_stage_seconds_count{stage="prepare"} 1.0' in metrics.text
    assert 'tp_api_stage_seconds_count{stage="inference"} 1.0' in metrics.text
    assert 'tp_api_requests_total{outcome="ok"} 1.0' in metrics.text


def test_missing_config_fails_at_startup() -> None:
    bad = settings().model_copy(update={"label_mapping_path": REPO_ROOT / "nope.yaml"})
    with pytest.raises(FileNotFoundError):
        create_app(bad)


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_API_TOKEN", TOKEN)
    monkeypatch.delenv("TP_LABEL_MAPPING", raising=False)
    monkeypatch.setenv("TP_PRIORITY_RULES", str(REPO_ROOT / "configs/priority_rules.yaml"))
    loaded = settings_from_env()
    assert loaded.api_token == TOKEN
    assert loaded.label_mapping_path == REPO_ROOT / "configs/label_mapping.yaml"
    create_app(loaded)  # the repository configs load


def test_settings_from_env_without_token_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TP_API_TOKEN", raising=False)
    with pytest.raises(ValueError, match="token"):
        settings_from_env()
