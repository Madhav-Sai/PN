"""Codex review fixes for the AI layer (M4-01, M4-06, M4-08)."""

import pytest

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
from packages.ai.outbound import OutboundPolicy, prepare_outbound
from packages.ai.router import Mode, ModelRouter


def request(content: str, untrusted: bool = True) -> ModelRequest:
    return ModelRequest(
        task=ModelTask.TRIAGE,
        prompt_version="t1",
        response_schema="s1",
        messages=(
            Message(role=Role.SYSTEM, content="Review evidence only."),
            Message(role=Role.USER, content=content, untrusted=untrusted),
        ),
    )


def test_the_input_limit_is_a_hard_bound_even_for_token_dense_text():
    # One emoji is 4 UTF-8 bytes: at 3 characters per token this would pass.
    dense = "\U0001f512" * (MAX_INPUT_TOKENS // 3)
    with pytest.raises(ValueError, match="input token limit"):
        request(dense)


def test_unredactable_content_is_a_structured_denial_not_a_crash():
    decision = prepare_outbound(
        request("before\x00after"),
        OutboundPolicy(cloud_allowed=True),
        approved_digest="x",
    )
    assert decision.allowed is False
    assert "redaction_unsupported_nul_bytes" in decision.reasons


class CutOff:
    name = "local-test"
    local = True

    def complete(self, request):
        return ModelResponse(
            finish_reason=FinishReason.LENGTH,
            text="{",
            usage=Usage(
                provider="local-test",
                model="m",
                local=True,
                input_tokens=900,
                output_tokens=4000,
                latency_ms=5000,
            ),
        )


def test_a_discarded_answer_keeps_its_usage():
    routed = ModelRouter(CutOff()).run(request("hello", untrusted=False))
    assert routed.mode is Mode.RULE_ONLY and routed.response is None
    assert routed.usage is not None and routed.usage.output_tokens == 4000
