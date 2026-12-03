from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.ai.contracts import (
    MAX_INPUT_TOKENS,
    FinishReason,
    Message,
    ModelRequest,
    ModelResponse,
    ModelTask,
    Role,
    Usage,
)
from packages.ai.mock import MockProvider
from packages.ai.outbound import OutboundPolicy, payload_digest
from packages.ai.router import Mode, ModelRouter
from packages.database.usage import record_usage

SYSTEM = Message(role=Role.SYSTEM, content="Review the supplied evidence.")


def request(content, *, max_output_tokens=100):
    return ModelRequest(
        task=ModelTask.TRIAGE,
        prompt_version="review-1",
        response_schema="triage.v1",
        messages=(SYSTEM, Message(role=Role.USER, content=content, untrusted=True)),
        max_output_tokens=max_output_tokens,
        classification="public",
    )


def test_multibyte_prompt_hits_conservative_limit():
    with pytest.raises(ValidationError, match="input token limit"):
        request("界" * (MAX_INPUT_TOKENS // 3 + 1))


def test_copied_request_is_checked_at_dispatch():
    provider = MockProvider()
    original = request("example")
    added = Message(role=Role.USER, content="x" * MAX_INPUT_TOKENS, untrusted=True)
    expanded = original.model_copy(update={"messages": (*original.messages, added)})
    assert ModelRouter(provider).run(expanded).reason == "model_input_limit"
    assert not provider.requests


def test_unsupported_outbound_redaction_is_a_denial():
    class Cloud:
        name = "synthetic-cloud"
        local = False

        def complete(self, _):
            pytest.fail("denied outbound content reached the provider")

    routed = ModelRouter(cloud=Cloud(), cloud_enabled=True).run(
        request("unsupported\x00content"),
        cloud_approved=True,
        policy=OutboundPolicy(cloud_allowed=True),
        approved_digest="unmatched",
    )
    assert routed.mode is Mode.RULE_ONLY
    assert routed.reason == "redaction_unavailable"


@pytest.mark.parametrize(
    "finish",
    [FinishReason.LENGTH, FinishReason.TIMEOUT, FinishReason.ERROR, FinishReason.STOP],
)
def test_rejected_output_preserves_remote_metering(finish):
    class Metered:
        name = "synthetic-model"
        local = False

        def complete(self, _):
            return ModelResponse(
                finish_reason=finish,
                text="{}",
                usage=Usage(
                    provider=self.name,
                    model="fixture",
                    local=False,
                    input_tokens=24,
                    output_tokens=12,
                    latency_ms=80,
                    cost_inr=0.15,
                    cost_basis="estimate",
                ),
            )

    class Capture:
        def execute(self, statement):
            self.values = statement.compile().params
            return self

        def scalar_one(self):
            return uuid4()

    req = request("example", max_output_tokens=10)
    routed = ModelRouter(cloud=Metered(), cloud_enabled=True).run(
        req,
        cloud_approved=True,
        policy=OutboundPolicy(cloud_allowed=True),
        approved_digest=payload_digest(req),
    )
    assert routed.mode is Mode.RULE_ONLY
    assert routed.response is None
    assert routed.usage is not None
    captured = Capture()
    reservation = uuid4()
    record_usage(
        captured,
        org_id=uuid4(),
        actor=uuid4(),
        request=req,
        routed=routed,
        reservation_id=reservation,
    )
    assert captured.values["local"] is False
    assert captured.values["output_tokens"] == 12
    assert captured.values["cost_inr"] == Decimal("0.15")
    assert captured.values["cost_basis"] == "estimate"
    assert captured.values["reservation_id"] == reservation
