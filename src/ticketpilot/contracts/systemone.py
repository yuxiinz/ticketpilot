"""S1 decision API (`POST /v1/systemone`), Chatwoot v4.19.0 CE.

Shapes come from docs/chatwoot-integration.md and the redacted Spike 1 recordings in
tests/fixtures/chatwoot/. Request models forbid unrecorded fields so that a change in Chatwoot's
payload fails the contract tests instead of being silently misread. The one unrecorded shape
allowed is a label `description` (S1b T13).
"""

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag

Probability = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Request ----------------------------------------------------------------------------------


class Message(_Contract):
    """One public transcript message; Chatwoot sends at most 20, oldest first."""

    sender: Literal["customer", "agent"]
    text: str


class Conversation(_Contract):
    messages: list[Message]


class State(_Contract):
    conversation: Conversation
    # Sent only with automation-condition questions (verified).
    customer_context: dict[str, Any] | None = None
    latest_message: Message | None = None


class LabelRef(_Contract):
    name: str = Field(min_length=1)
    # Omitted by Chatwoot when empty (verified); the non-empty shape is unrecorded (S1b T13).
    description: str | None = None


class LabelInstructions(_Contract):
    """A label-suggestion question: does this account label apply?"""

    label: LabelRef
    question: str


class ConditionInstructions(_Contract):
    """An automation-rule AI condition. Unsupported in v1: answered with HTTP 422."""

    description: str
    question: str


class NoulCriteria(_Contract):
    true: str
    false: str


class QuestionKind(StrEnum):
    LABEL = "label"
    PRIORITY = "priority"
    CONDITION = "condition"


def _noul_instructions_tag(value: object) -> str | None:
    """Label questions carry `label`; condition questions carry `description` (never both)."""
    if isinstance(value, dict):
        keys = set(value)
    elif isinstance(value, BaseModel):
        keys = set(type(value).model_fields)
    else:
        return None
    if "label" in keys and "description" not in keys:
        return "label"
    if "description" in keys and "label" not in keys:
        return "condition"
    return None


NoulInstructions = Annotated[
    Annotated[LabelInstructions, Tag("label")] | Annotated[ConditionInstructions, Tag("condition")],
    Discriminator(_noul_instructions_tag),
]


class NoulQuestion(_Contract):
    """A yes/no question answered with a score in [0, 1]; Chatwoot's cutoff is 0.5."""

    type: Literal["noul"]
    instructions: NoulInstructions
    criteria: NoulCriteria

    @property
    def kind(self) -> QuestionKind:
        if isinstance(self.instructions, ConditionInstructions):
            return QuestionKind.CONDITION
        return QuestionKind.LABEL


class ChoiceQuestion(_Contract):
    """Pick one option from `criteria`; in v4.19.0 only the priority suggestion uses it."""

    type: Literal["choice"]
    instructions: str
    criteria: dict[str, str] = Field(min_length=1)

    @property
    def kind(self) -> QuestionKind:
        return QuestionKind.PRIORITY


Question = Annotated[NoulQuestion | ChoiceQuestion, Field(discriminator="type")]


class SystemOneRequest(_Contract):
    model: str
    state: State
    # Keys are opaque ("0", "1", ..., "priority"); their order is part of the request identity.
    questions: dict[str, Question] = Field(min_length=1)

    @property
    def has_condition_questions(self) -> bool:
        return any(q.kind is QuestionKind.CONDITION for q in self.questions.values())

    def label_questions(self) -> dict[str, NoulQuestion]:
        """Label-suggestion questions in request order."""
        return {
            key: q
            for key, q in self.questions.items()
            if isinstance(q, NoulQuestion) and q.kind is QuestionKind.LABEL
        }


# --- Response ---------------------------------------------------------------------------------


class NoulAnswer(_Contract):
    type: Literal["noul"] = "noul"
    noul: Probability


class ChoiceAnswer(_Contract):
    type: Literal["choice"] = "choice"
    choice: str
    # Ignored by the UI (verified); still required on the wire.
    confidence: Probability


Answer = Annotated[NoulAnswer | ChoiceAnswer, Field(discriminator="type")]


class Usage(_Contract):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class SystemOneResponse(_Contract):
    model: str
    answers: dict[str, Answer]
    usage: Usage


def check_response_answers(request: SystemOneRequest, response: SystemOneResponse) -> None:
    """Raise ValueError unless every question is answered exactly once with a matching answer."""
    missing = [k for k in request.questions if k not in response.answers]
    extra = [k for k in response.answers if k not in request.questions]
    if missing or extra:
        raise ValueError(f"answers do not match questions: missing={missing}, extra={extra}")
    for key, question in request.questions.items():
        answer = response.answers[key]
        if answer.type != question.type:
            raise ValueError(f"question {key!r} is {question.type!r}, answer is {answer.type!r}")
        if (
            isinstance(answer, ChoiceAnswer)
            and isinstance(question, ChoiceQuestion)
            and answer.choice not in question.criteria
        ):
            raise ValueError(
                f"question {key!r}: choice {answer.choice!r} is not one of "
                f"{list(question.criteria)}"
            )
