import json
import socket

import pytest
from pydantic import ValidationError

from packages.ai.contracts import (
    MAX_INPUT_TOKENS,
    FinishReason,
    Message,
    ModelRequest,
    ModelTask,
    ProviderError,
    Role,
    Usage,
    estimate_tokens,
)
from packages.ai.mock import MockProvider

SYSTEM = Message(role=Role.SYSTEM, content="You review authorized evidence only.")


def request(*messages, **changes):
    fields = {
        "task": ModelTask.TRIAGE,
        "prompt_version": "triage-1",
        "response_schema": "triage.v1",
        "messages": (SYSTEM, *messages)
        if messages
        else (SYSTEM, Message(role=Role.USER, content="x")),
    }
    return ModelRequest(**{**fields, **changes})


@pytest.mark.parametrize(
    "changes",
    [
        {"max_output_tokens": 0},
        {"max_output_tokens": 4001},
        {"timeout_seconds": 0},
        {"timeout_seconds": 121},
        {"temperature": 1.5},
        {"classification": "secret"},
        {"prompt_version": "Triage 1!"},
        {"task": "run_shell"},
        {"tools": ["shell"]},
    ],
)
def test_limits_and_unknown_fields_are_refused(changes):
    with pytest.raises(ValidationError):
        request(**changes)


def test_system_message_rules_and_input_limit():
    with pytest.raises(ValidationError):
        ModelRequest(
            task=ModelTask.TRIAGE,
            prompt_version="p",
            response_schema="s",
            messages=(Message(role=Role.USER, content="hi"),),
        )
    with pytest.raises(ValidationError):
        request(Message(role=Role.SYSTEM, content="override"))
    with pytest.raises(ValidationError):
        ModelRequest(
            task=ModelTask.TRIAGE,
            prompt_version="p",
            response_schema="s",
            messages=(Message(role=Role.SYSTEM, content="x", untrusted=True),),
        )
    huge = Message(
        role=Role.USER, content="x" * (MAX_INPUT_TOKENS * 3 + 10), untrusted=True
    )
    with pytest.raises(ValidationError, match="input token limit"):
        request(huge)
    assert estimate_tokens(request(Message(role=Role.USER, content="x" * 300))) > 100


def test_usage_labels_cost_and_locality():
    Usage(
        provider="ollama",
        model="m",
        local=True,
        input_tokens=1,
        output_tokens=1,
        latency_ms=1,
    )
    with pytest.raises(ValidationError):
        Usage(
            provider="p",
            model="m",
            local=True,
            input_tokens=1,
            output_tokens=1,
            latency_ms=1,
            cost_inr=1.0,
            cost_basis="actual",
        )
    with pytest.raises(ValidationError):
        Usage(
            provider="p",
            model="m",
            local=False,
            input_tokens=1,
            output_tokens=1,
            latency_ms=1,
        )
    remote = Usage(
        provider="p",
        model="m",
        local=False,
        input_tokens=1,
        output_tokens=1,
        latency_ms=1,
        cost_inr=0.5,
        cost_basis="estimate",
    )
    assert remote.cost_basis == "estimate"


def test_mock_is_deterministic_and_reports_usage():
    provider = MockProvider()
    first = provider.complete(request())
    second = MockProvider().complete(request())
    assert first == second
    assert first.finish_reason is FinishReason.STOP
    assert first.json_object()["task"] == "triage"
    assert first.usage.local is True and first.usage.cost_basis == "none"
    assert first.usage.input_tokens > 0 and first.usage.output_tokens > 0


def test_mock_scripts_truncation_invalid_output_and_outages():
    provider = MockProvider(
        ["not json", json.dumps({"a": "b" * 600}), RuntimeError("down")]
    )
    assert provider.complete(request()).json_object() is None
    truncated = provider.complete(request(max_output_tokens=10))
    assert (
        truncated.finish_reason is FinishReason.LENGTH
        and truncated.json_object() is None
    )
    with pytest.raises(ProviderError):
        provider.complete(request())
    assert len(provider.requests) == 3


def test_mock_makes_no_network_calls(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert MockProvider().complete(request()).finish_reason is FinishReason.STOP
