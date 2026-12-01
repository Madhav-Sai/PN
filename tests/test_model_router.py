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
