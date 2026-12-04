import pytest

from packages.ai.contracts import (
    FinishReason,
    Message,
    ModelRequest,
    ModelResponse,
    ModelTask,
    Role,
    Usage,
)
from packages.ai.mock import MockProvider
from packages.ai.outbound import OutboundPolicy, prepare_outbound
from packages.ai.router import Mode, ModelRouter


class SpyCloud:
    name = "cloud"
    local = False

    def __init__(self):
        self.calls = 0

    def complete(self, request):
        self.calls += 1
        return ModelResponse(
            finish_reason=FinishReason.STOP,
            text="{}",
            usage=Usage(
                provider="cloud",
                model="c",
                local=False,
                input_tokens=1,
                output_tokens=1,
                latency_ms=1,
                cost_inr=0.1,
                cost_basis="estimate",
            ),
        )


def request(classification="confidential"):
    return ModelRequest(
        task=ModelTask.TRIAGE,
        prompt_version="triage-1",
        response_schema="triage.v1",
        classification=classification,
        messages=(
            Message(role=Role.SYSTEM, content="s"),
            Message(role=Role.USER, content="u"),
        ),
    )


def test_local_success_uses_the_model():
    routed = ModelRouter(MockProvider()).run(request())
    assert (
        routed.mode is Mode.MODEL and routed.provider == "mock" and not routed.degraded
    )


@pytest.mark.parametrize(
    ("script", "reason"),
    [([RuntimeError("down")], "mock_unavailable"), (["x" * 5000], "mock_length")],
)
def test_local_failure_falls_back_to_rules_and_never_to_cloud(script, reason):
    cloud = SpyCloud()
    router = ModelRouter(MockProvider(script), cloud, cloud_enabled=True)
    small = request().model_copy(update={"max_output_tokens": 10})
    routed = router.run(small, cloud_approved=True)
    assert routed.mode is Mode.RULE_ONLY and routed.degraded and routed.reason == reason
    assert cloud.calls == 0


@pytest.mark.parametrize(
    ("enabled", "approved", "classification", "reason"),
    [
        (False, True, "confidential", "no_provider"),
        (True, False, "confidential", "cloud_not_approved"),
        (True, True, "restricted", "restricted_data"),
    ],
)
def test_cloud_needs_enablement_approval_and_unrestricted_data(
    enabled, approved, classification, reason
):
    cloud = SpyCloud()
    routed = ModelRouter(None, cloud, cloud_enabled=enabled).run(
        request(classification), cloud_approved=approved
    )
    assert routed.mode is Mode.RULE_ONLY and cloud.calls == 0
    assert routed.reason == reason


def test_cloud_runs_only_when_every_condition_holds():
    cloud = SpyCloud()
    policy = OutboundPolicy(cloud_allowed=True, max_classification="confidential")
    digest = prepare_outbound(request(), policy, approved_digest=None).digest
    router = ModelRouter(None, cloud, cloud_enabled=True)
    assert (
        router.run(request(), cloud_approved=True).reason
        == "cloud_not_allowed_by_policy"
    )
    routed = router.run(
        request(), cloud_approved=True, policy=policy, approved_digest=digest
    )
    assert routed.mode is Mode.MODEL and cloud.calls == 1


def test_no_providers_means_rule_only_and_slots_are_typed():
    assert ModelRouter().run(request()).mode is Mode.RULE_ONLY
    with pytest.raises(ValueError):
        ModelRouter(SpyCloud())
    with pytest.raises(ValueError):
        ModelRouter(None, MockProvider())


# --- H-01 circuit breaker ----------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _failing_router(clock):
    from packages.ai.contracts import ProviderError
    from packages.ai.mock import MockProvider
    from packages.ai.router import CircuitBreaker, ModelRouter

    provider = MockProvider([ProviderError("down")] * 20)
    breaker = CircuitBreaker(threshold=3, cooldown=60, clock=clock)
    return provider, ModelRouter(provider, breaker=breaker)


def test_a_failing_model_opens_the_circuit_and_stops_being_called():
    clock = _Clock()
    provider, router = _failing_router(clock)
    reasons = [router.run(request()).reason for _ in range(6)]
    assert reasons == ["mock_unavailable"] * 3 + ["mock_circuit_open"] * 3
    assert len(provider.requests) == 3  # No calls while open.
    assert router.breaker.open


def test_after_cooldown_one_trial_request_decides():
    from packages.ai.mock import MockProvider

    clock = _Clock()
    provider, router = _failing_router(clock)
    for _ in range(3):
        router.run(request())
    clock.now = 61
    assert router.run(request()).reason == "mock_unavailable"  # Trial failed.
    assert router.run(request()).reason == "mock_circuit_open"  # Reopened.
    assert len(provider.requests) == 4
    # The provider recovers: the next trial closes the circuit.
    router.local = MockProvider()
    clock.now = 200
    assert router.run(request()).mode.value == "model"
    assert not router.breaker.open
    assert router.run(request()).mode.value == "model"


def test_an_unexpected_error_does_not_leave_the_circuit_half_open():
    from packages.ai.mock import MockProvider

    clock = _Clock()
    _, router = _failing_router(clock)
    for _ in range(3):
        router.run(request())
    clock.now = 61
    router.local = MockProvider([RuntimeError("bug")])
    try:
        router.run(request())
    except RuntimeError:
        pass
    clock.now = 200
    router.local = MockProvider()
    assert router.run(request()).mode.value == "model"


def test_only_one_trial_request_while_half_open():
    """Review H-01: while the single trial is outstanding, others stay rule-only."""
    from packages.ai.router import CircuitBreaker

    clock = _Clock()
    breaker = CircuitBreaker(threshold=1, cooldown=60, clock=clock)
    breaker.record(False)
    assert breaker.open and not breaker.allow()
    clock.now = 61
    assert breaker.allow()  # The trial.
    assert not breaker.allow()  # Anyone else while it runs.
    breaker.record(True)
    assert breaker.allow() and not breaker.open
