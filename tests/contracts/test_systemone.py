"""S1 decision API contract (docs/chatwoot-integration.md, task A2)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from ticketpilot.contracts.systemone import (
    ChoiceAnswer,
    ConditionInstructions,
    LabelInstructions,
    NoulAnswer,
    QuestionKind,
    SystemOneRequest,
    SystemOneResponse,
    Usage,
    check_response_answers,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
NOUL_CRITERIA = {"true": "clearly about it", "false": "about something else"}


def label_question(name: str, description: str | None = None) -> dict[str, Any]:
    label: dict[str, Any] = {"name": name}
    if description is not None:
        label["description"] = description
    return {
        "type": "noul",
        "instructions": {"label": label, "question": "Does `label` describe ...?"},
        "criteria": NOUL_CRITERIA,
    }


def request_body(questions: dict[str, Any]) -> dict[str, Any]:
    return {
        "model": "jev-latest",
        "state": {"conversation": {"messages": [{"sender": "customer", "text": "refund please"}]}},
        "questions": questions,
    }


PRIORITY_QUESTION = {
    "type": "choice",
    "instructions": "How urgently ...?",
    "criteria": {"urgent": "u", "high": "h", "medium": "m", "low": "l"},
}


# --- Recorded traffic -------------------------------------------------------------------------


def test_every_recorded_request_parses(s1_records: list[dict[str, Any]]) -> None:
    assert len(s1_records) == 20  # Spike 1: 20 S1 requests
    for record in s1_records:
        assert record["path"] == "/v1/systemone"
        SystemOneRequest.model_validate(record["body"])


def test_recorded_callers_match_spike1(s1_records: list[dict[str, Any]]) -> None:
    requests = [SystemOneRequest.model_validate(r["body"]) for r in s1_records]
    kinds = [frozenset(q.kind for q in req.questions.values()) for req in requests]
    assert kinds.count(frozenset({QuestionKind.LABEL})) == 1
    assert kinds.count(frozenset({QuestionKind.PRIORITY})) == 1
    assert kinds.count(frozenset({QuestionKind.CONDITION})) == 18


def test_recorded_label_request_is_name_only(s1_records: list[dict[str, Any]]) -> None:
    requests = [SystemOneRequest.model_validate(r["body"]) for r in s1_records]
    (labels,) = [r for r in requests if r.label_questions()]
    names = [q.instructions.label.name for q in labels.label_questions().values()]
    assert names == ["billing", "bug", "refund", "shipping"]
    assert all(q.instructions.label.description is None for q in labels.label_questions().values())
    assert labels.state.latest_message is None
    assert labels.state.customer_context is None


def test_recorded_condition_requests_carry_latest_message(
    s1_records: list[dict[str, Any]],
) -> None:
    requests = [SystemOneRequest.model_validate(r["body"]) for r in s1_records]
    conditions = [r for r in requests if r.has_condition_questions]
    assert len(conditions) == 18
    for req in conditions:
        assert req.state.latest_message is not None
        assert req.state.customer_context is not None


def test_recorded_transcript_order_is_preserved(s1_records: list[dict[str, Any]]) -> None:
    body = s1_records[-1]["body"]
    req = SystemOneRequest.model_validate(body)
    assert [m.text for m in req.state.conversation.messages] == [
        m["text"] for m in body["state"]["conversation"]["messages"]
    ]


# --- Request shapes ---------------------------------------------------------------------------


def test_question_order_is_preserved() -> None:
    req = SystemOneRequest.model_validate(
        request_body({"2": label_question("b"), "0": label_question("a"), "1": label_question("c")})
    )
    assert list(req.questions) == ["2", "0", "1"]


def test_label_with_description_is_accepted() -> None:
    # The payload shape with a description is unrecorded until S1b T13; the contract allows it.
    req = SystemOneRequest.model_validate(request_body({"0": label_question("vip", "big spender")}))
    question = req.questions["0"]
    assert question.kind is QuestionKind.LABEL
    assert isinstance(question.instructions, LabelInstructions)
    assert question.instructions.label.description == "big spender"


def test_condition_is_recognized_by_description() -> None:
    condition = {
        "type": "noul",
        "instructions": {"description": "customer wants a refund", "question": "Does ...?"},
        "criteria": NOUL_CRITERIA,
    }
    req = SystemOneRequest.model_validate(
        request_body({"0": condition, "1": label_question("billing")})
    )
    assert req.has_condition_questions
    assert isinstance(req.questions["0"].instructions, ConditionInstructions)
    assert req.questions["0"].kind is QuestionKind.CONDITION
    assert list(req.label_questions()) == ["1"]


def test_priority_question_is_choice() -> None:
    req = SystemOneRequest.model_validate(request_body({"priority": PRIORITY_QUESTION}))
    assert req.questions["priority"].kind is QuestionKind.PRIORITY
    assert not req.has_condition_questions


@pytest.mark.parametrize(
    "question",
    [
        # noul instructions that are neither a label nor a condition
        {"type": "noul", "instructions": {"question": "?"}, "criteria": NOUL_CRITERIA},
        # both label and description: an unrecorded shape
        {
            "type": "noul",
            "instructions": {"label": {"name": "a"}, "description": "d", "question": "?"},
            "criteria": NOUL_CRITERIA,
        },
        # unknown question type
        {"type": "score", "instructions": "?", "criteria": {}},
        # choice without options
        {"type": "choice", "instructions": "?", "criteria": {}},
        # unrecorded extra field
        {**label_question("a"), "weight": 2},
    ],
)
def test_unrecorded_question_shapes_are_rejected(question: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SystemOneRequest.model_validate(request_body({"0": question}))


def test_unknown_sender_is_rejected() -> None:
    body = request_body({"0": label_question("a")})
    body["state"]["conversation"]["messages"] = [{"sender": "system", "text": "x"}]
    with pytest.raises(ValidationError):
        SystemOneRequest.model_validate(body)


# --- Responses --------------------------------------------------------------------------------


def mixed_request() -> SystemOneRequest:
    return SystemOneRequest.model_validate(
        request_body({"0": label_question("billing"), "priority": PRIORITY_QUESTION})
    )


def complete_response() -> SystemOneResponse:
    return SystemOneResponse(
        model="ticketpilot-m1@keyword",
        answers={
            "0": NoulAnswer(noul=0.87),
            "priority": ChoiceAnswer(choice="high", confidence=0.74),
        },
        usage=Usage(input_tokens=0, output_tokens=0),
    )


def test_complete_response_validates_against_request() -> None:
    check_response_answers(mixed_request(), complete_response())


def test_response_serializes_to_wire_shape() -> None:
    assert complete_response().model_dump(mode="json") == {
        "model": "ticketpilot-m1@keyword",
        "answers": {
            "0": {"type": "noul", "noul": 0.87},
            "priority": {"type": "choice", "choice": "high", "confidence": 0.74},
        },
        "usage": {"input_tokens": 0, "output_tokens": 0},
    }


def test_missing_answer_is_rejected() -> None:
    response = complete_response()
    del response.answers["priority"]
    with pytest.raises(ValueError, match="priority"):
        check_response_answers(mixed_request(), response)


def test_extra_answer_is_rejected() -> None:
    response = complete_response()
    response.answers["9"] = NoulAnswer(noul=0.1)
    with pytest.raises(ValueError, match="9"):
        check_response_answers(mixed_request(), response)


def test_answer_type_must_match_question_type() -> None:
    response = complete_response()
    response.answers["priority"] = NoulAnswer(noul=0.5)
    with pytest.raises(ValueError, match="priority"):
        check_response_answers(mixed_request(), response)


def test_choice_must_be_a_criteria_option() -> None:
    response = complete_response()
    response.answers["priority"] = ChoiceAnswer(choice="critical", confidence=0.5)
    with pytest.raises(ValueError, match="critical"):
        check_response_answers(mixed_request(), response)


@pytest.mark.parametrize("score", [-0.01, 1.01, float("nan")])
def test_noul_score_must_be_a_probability(score: float) -> None:
    with pytest.raises(ValidationError):
        NoulAnswer(noul=score)


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_choice_confidence_must_be_a_probability(confidence: float) -> None:
    with pytest.raises(ValidationError):
        ChoiceAnswer(choice="high", confidence=confidence)


# --- Examples in docs/chatwoot-integration.md -------------------------------------------------


def doc_json_example(heading: str) -> dict[str, Any]:
    doc = (REPO_ROOT / "docs" / "chatwoot-integration.md").read_text(encoding="utf-8")
    section = doc.split(f"### {heading}", 1)[1]
    match = re.search(r"```json\n(.*?)```", section, re.DOTALL)
    assert match, f"no JSON example under '### {heading}'"
    return json.loads(match.group(1))


def test_documented_examples_validate() -> None:
    request = SystemOneRequest.model_validate(doc_json_example("Request (verified)"))
    response = SystemOneResponse.model_validate(doc_json_example("Response"))
    check_response_answers(request, response)
