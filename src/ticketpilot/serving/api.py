"""tp-api: the S1 decision endpoint Chatwoot calls, plus /healthz and /metrics (F1, F2).

Order of checks per request: bearer token → contract → condition rejection → answers.
Fail safe per surface (architecture principle 9): condition questions get HTTP 422; on an
internal error every label question gets 0 and priority gets the heuristic default.
"""

import hmac
import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from ticketpilot.contracts.configs import LabelMapping, PriorityRules, load_yaml_config
from ticketpilot.contracts.systemone import (
    Answer,
    ChoiceAnswer,
    ChoiceQuestion,
    LabelInstructions,
    NoulAnswer,
    NoulQuestion,
    SystemOneRequest,
    SystemOneResponse,
    Usage,
)
from ticketpilot.contracts.text import NormalizedTranscript, Turn
from ticketpilot.text import normalize_transcript
from ticketpilot.triage.keyword import KeywordLabelScorer, LabelScorer
from ticketpilot.triage.priority import choose_priority, default_priority

log = logging.getLogger("ticketpilot.serving")

MODEL_NAME = "ticketpilot-m1@keyword"
DISPLAY_CUTOFF = 0.5  # Chatwoot shows labels with score >= 0.5
REPO_ROOT = Path(__file__).resolve().parents[3]


class ServingSettings(BaseModel):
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


def settings_from_env() -> ServingSettings:
    """TP_API_TOKEN (required), TP_LABEL_MAPPING and TP_PRIORITY_RULES (repository defaults)."""
    return ServingSettings(
        api_token=os.environ.get("TP_API_TOKEN", ""),
        label_mapping_path=Path(
            os.environ.get("TP_LABEL_MAPPING", REPO_ROOT / "configs/label_mapping.yaml")
        ),
        priority_rules_path=Path(
            os.environ.get("TP_PRIORITY_RULES", REPO_ROOT / "configs/priority_rules.yaml")
        ),
    )


class Metrics:
    """Per-app registry, so each app instance (and test) starts from zero."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "tp_api_requests", "S1 requests by outcome", ["outcome"], registry=self.registry
        )
        self.contract_errors = Counter(
            "tp_api_contract_errors", "S1 payloads that failed the contract", registry=self.registry
        )
        self.condition_rejected = Counter(
            "tp_api_condition_rejected",
            "S1 requests rejected for condition questions",
            registry=self.registry,
        )
        self.internal_errors = Counter(
            "tp_api_internal_errors",
            "fail-safe answers after an internal error",
            registry=self.registry,
        )
        self.unmapped_labels = Counter(
            "tp_api_unmapped_labels",
            "label questions not in the label mapping",
            ["label"],
            registry=self.registry,
        )
        self.zero_suggestion = Counter(
            "tp_api_zero_suggestion_requests",
            "label requests with no score >= 0.5",
            registry=self.registry,
        )
        self.stage_seconds = Histogram(
            "tp_api_stage_seconds", "S1 latency per stage", ["stage"], registry=self.registry
        )

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            self.stage_seconds.labels(stage=name).observe(time.perf_counter() - start)


def is_authorized(header: str | None, token: str) -> bool:
    scheme, _, value = (header or "").partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(value.encode(), token.encode())


def _transcript(request: SystemOneRequest) -> NormalizedTranscript:
    messages = request.state.conversation.messages
    return normalize_transcript([Turn(role=m.sender, text=m.text) for m in messages])


def _label_name(question: NoulQuestion) -> str:
    assert isinstance(question.instructions, LabelInstructions)
    return question.instructions.label.name


class Answerer:
    """Answers label and priority questions with the keyword baseline and heuristic rules."""

    def __init__(
        self,
        mapping: LabelMapping,
        rules: PriorityRules,
        scorer: LabelScorer,
        metrics: Metrics,
    ) -> None:
        self.mapping = mapping
        self.rules = rules
        self.scorer = scorer
        self.metrics = metrics

    def answer(self, request: SystemOneRequest) -> dict[str, Answer]:
        try:
            answers = self._answer(request)
            self.metrics.requests.labels(outcome="ok").inc()
        except Exception:
            log.exception("internal error; returning fail-safe answers")
            self.metrics.internal_errors.inc()
            self.metrics.requests.labels(outcome="fail_safe").inc()
            answers = self._fail_safe(request)
        labels = request.label_questions()
        if labels and not any(
            isinstance(answers[k], NoulAnswer) and answers[k].noul >= DISPLAY_CUTOFF for k in labels
        ):
            self.metrics.zero_suggestion.inc()
        return answers

    def _answer(self, request: SystemOneRequest) -> dict[str, Answer]:
        with self.metrics.stage("prepare"):
            transcript = _transcript(request)
            names = {key: _label_name(q) for key, q in request.label_questions().items()}
            mapped = list(
                dict.fromkeys(n for n in names.values() if n in self.mapping.account_labels)
            )
            for name in dict.fromkeys(
                n for n in names.values() if n not in self.mapping.account_labels
            ):
                log.warning("unmapped label %r answered with 0", name)
                self.metrics.unmapped_labels.labels(label=name).inc()
        with self.metrics.stage("inference"):
            scores = self.scorer.score(transcript, mapped)
            answers: dict[str, Answer] = {}
            for key, question in request.questions.items():
                if isinstance(question, ChoiceQuestion):
                    choice = choose_priority(transcript, self.rules, list(question.criteria))
                    answers[key] = ChoiceAnswer(choice=choice, confidence=self.rules.confidence)
                else:
                    name = names[key]
                    score = scores[name].returned_score if name in scores else 0.0
                    answers[key] = NoulAnswer(noul=score)
        return answers

    def _fail_safe(self, request: SystemOneRequest) -> dict[str, Answer]:
        answers: dict[str, Answer] = {}
        for key, question in request.questions.items():
            if isinstance(question, ChoiceQuestion):
                choice = default_priority(self.rules, list(question.criteria))
                answers[key] = ChoiceAnswer(choice=choice, confidence=self.rules.confidence)
            else:
                answers[key] = NoulAnswer(noul=0.0)
        return answers


def create_app(settings: ServingSettings, label_scorer: LabelScorer | None = None) -> FastAPI:
    """Build tp-api; configs are loaded now, so a missing or invalid config fails at startup."""
    mapping = load_yaml_config(settings.label_mapping_path, LabelMapping)
    rules = load_yaml_config(settings.priority_rules_path, PriorityRules)
    metrics = Metrics()
    answerer = Answerer(mapping, rules, label_scorer or KeywordLabelScorer(), metrics)
    app = FastAPI(title="tp-api", docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/v1/systemone")
    async def systemone(request: Request) -> Response:
        if not is_authorized(request.headers.get("authorization"), settings.api_token):
            metrics.requests.labels(outcome="unauthorized").inc()
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        try:
            payload = SystemOneRequest.model_validate_json(await request.body())
        except ValidationError as error:
            metrics.contract_errors.inc()
            metrics.requests.labels(outcome="contract_error").inc()
            log.warning("S1 payload failed the contract: %d errors", error.error_count())
            detail = error.errors(include_url=False, include_context=False, include_input=False)
            return JSONResponse({"error": "invalid request", "detail": detail}, status_code=422)
        if payload.has_condition_questions:
            metrics.condition_rejected.inc()
            metrics.requests.labels(outcome="condition_rejected").inc()
            return JSONResponse(
                {"error": "automation conditions are not supported"}, status_code=422
            )
        response = SystemOneResponse(
            model=MODEL_NAME,
            answers=answerer.answer(payload),
            usage=Usage(input_tokens=0, output_tokens=0),
        )
        return JSONResponse(response.model_dump(mode="json"))

    @app.get("/healthz")
    def healthz() -> dict[str, object]:
        return {
            "status": "ok",
            "model": MODEL_NAME,
            "label_mapping_version": mapping.version,
            "priority_rules_version": rules.version,
        }

    @app.get("/metrics")
    def prometheus_metrics() -> Response:
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    return app


def app_from_env() -> FastAPI:
    """ASGI entry point: `uvicorn --factory ticketpilot.serving.api:app_from_env`."""
    return create_app(settings_from_env())
