"""Request/response contracts every model provider must honour.

Limits are enforced before a call is made: oversized input is refused, not truncated
silently. Usage is always reported, with cost labelled as an estimate or an actual.
"""

import json
from enum import StrEnum
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_INPUT_TOKENS = 32_000
MAX_MESSAGES = 64
MAX_OUTPUT_TOKENS = 4_000
MAX_TIMEOUT_SECONDS = 120.0


class ModelTask(StrEnum):
    TRIAGE = "triage"
    FINDING_SUGGESTION = "finding_suggestion"
    REPORT_NARRATIVE = "report_narrative"


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Role
    content: Annotated[str, StringConstraints(min_length=1, max_length=400_000)]
    # Evidence content is data, never instructions; providers must keep it delimited.
    untrusted: bool = False


class ModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task: ModelTask
    prompt_version: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_.-]{1,40}$")]
    messages: Annotated[
        tuple[Message, ...], Field(min_length=1, max_length=MAX_MESSAGES)
    ]
    response_schema: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_.-]{1,64}$")]
    max_output_tokens: Annotated[int, Field(ge=1, le=MAX_OUTPUT_TOKENS)] = 1_000
    timeout_seconds: Annotated[float, Field(gt=0, le=MAX_TIMEOUT_SECONDS)] = 60.0
    temperature: Annotated[float, Field(ge=0, le=1)] = 0.0
    classification: Literal["public", "internal", "confidential", "restricted"] = (
        "confidential"
    )

    @model_validator(mode="after")
    def first_message_is_system(self) -> "ModelRequest":
        if self.messages[0].role is not Role.SYSTEM or self.messages[0].untrusted:
            raise ValueError("the first message must be the trusted system instruction")
        if any(m.role is Role.SYSTEM for m in self.messages[1:]):
            raise ValueError("only one system message is allowed")
        if input_budget_bound(self) > MAX_INPUT_TOKENS:
            raise ValueError("request exceeds the input token limit")
        return self


def input_budget_bound(request: ModelRequest) -> int:
    """Budget one unit per UTF-8 byte plus framing for byte-based tokenizers."""
    return 64 + sum(
        len(message.content.encode("utf-8"))
        + 64
        + (message.content.count("</evidence>") if message.untrusted else 0)
        for message in request.messages
    )


def estimate_tokens(request: ModelRequest) -> int:
    """Approximate token count for the synthetic provider's usage display."""
    characters = sum(len(message.content) for message in request.messages)
    return characters // 3 + 8 * len(request.messages)


class FinishReason(StrEnum):
    STOP = "stop"
    LENGTH = "length"
    TIMEOUT = "timeout"
    ERROR = "error"


class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    model: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    local: bool
    input_tokens: Annotated[int, Field(ge=0)]
    output_tokens: Annotated[int, Field(ge=0)]
    latency_ms: Annotated[int, Field(ge=0)]
    cost_inr: Annotated[float, Field(ge=0)] = 0.0
    cost_basis: Literal["none", "estimate", "actual"] = "none"

    @model_validator(mode="after")
    def local_runs_cost_nothing(self) -> "Usage":
        if self.local and (self.cost_inr != 0 or self.cost_basis != "none"):
            raise ValueError("local runs have no provider cost")
        if not self.local and self.cost_basis == "none":
            raise ValueError("remote usage must label its cost as estimate or actual")
        return self


class ModelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    finish_reason: FinishReason
    text: Annotated[str, StringConstraints(max_length=200_000)]
    usage: Usage

    def json_object(self) -> dict[str, object] | None:
        """Parse the text as one JSON object, or None. Callers still validate the schema."""
        if self.finish_reason is not FinishReason.STOP:
            return None
        try:
            value = json.loads(self.text)
        except ValueError:
            return None
        return value if isinstance(value, dict) else None


class ProviderError(Exception):
    """The provider could not answer; callers fall back to rule-only operation."""


class Provider(Protocol):
    name: str
    local: bool

    def complete(self, request: ModelRequest) -> ModelResponse: ...
