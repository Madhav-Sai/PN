"""The boundary check for anything that would leave the private deployment.

Local providers stay inside the boundary. A remote provider receives a request only
if policy allows it, the data is not restricted and within the policy's ceiling,
every untrusted message redacts cleanly (no ambiguity), and a human approved the
exact redacted payload by digest.
"""

import hashlib
from dataclasses import dataclass, field

from packages.ai.contracts import Message, ModelRequest
from packages.domain.redaction import redact_text

RANK = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}


@dataclass(frozen=True)
class OutboundPolicy:
    """Engagement provider policy. Cloud is off unless the data owner enabled it."""

    cloud_allowed: bool = False
    max_classification: str = "internal"

    def __post_init__(self) -> None:
        if (
            self.max_classification not in RANK
            or self.max_classification == "restricted"
        ):
            raise ValueError("restricted data can never be allowed out")


@dataclass(frozen=True)
class OutboundDecision:
    allowed: bool
    reasons: tuple[str, ...] = ()
    request: ModelRequest | None = None
    digest: str | None = None
    masked: int = 0
    findings: list[str] = field(default_factory=list)


def payload_digest(request: ModelRequest) -> str:
    return hashlib.sha256(request.model_dump_json().encode()).hexdigest()


def prepare_outbound(
    request: ModelRequest, policy: OutboundPolicy, *, approved_digest: str | None
) -> OutboundDecision:
    reasons: list[str] = []
    if not policy.cloud_allowed:
        reasons.append("cloud_not_allowed_by_policy")
    if request.classification == "restricted":
        reasons.append("restricted_data")
    elif RANK[request.classification] > RANK[policy.max_classification]:
        reasons.append("classification_above_policy")

    messages: list[Message] = []
    masked = 0
    ambiguous = False
    for message in request.messages:
        if not message.untrusted:
            messages.append(message)
            continue
        result = redact_text(message.content)
        if result.text is None:
            # Content the redactor refuses is never sent: a structured denial.
            reasons.append(f"redaction_unsupported_{result.unsupported}")
            continue
        masked += sum(hit.action.value == "masked" for hit in result.hits)
        ambiguous = ambiguous or result.ambiguous
        messages.append(message.model_copy(update={"content": result.text}))
    if ambiguous:
        reasons.append("ambiguous_content_needs_review")

    prepared = request.model_copy(update={"messages": tuple(messages)})
    digest = payload_digest(prepared)
    if approved_digest is None:
        reasons.append("preview_not_approved")
    elif approved_digest != digest:
        reasons.append("approved_preview_differs")
    if reasons:
        return OutboundDecision(False, tuple(reasons), None, digest, masked)
    return OutboundDecision(True, (), prepared, digest, masked)
