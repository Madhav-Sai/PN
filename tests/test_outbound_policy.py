"""Secret-shaped values are assembled at runtime; the repository holds no token literal."""

import pytest

from packages.ai.contracts import Message, ModelRequest, ModelTask, Role
from packages.ai.outbound import OutboundPolicy, payload_digest, prepare_outbound
from packages.ai.router import Mode, ModelRouter
from tests.test_model_router import SpyCloud
from tests.test_redaction import AWS, PASSWORD, RANDOM

POLICY = OutboundPolicy(cloud_allowed=True, max_classification="confidential")


def request(evidence, classification="confidential"):
    return ModelRequest(
        task=ModelTask.TRIAGE,
        prompt_version="triage-1",
        response_schema="triage.v1",
        classification=classification,
        messages=(
            Message(role=Role.SYSTEM, content="Review authorized evidence."),
            Message(role=Role.USER, content=evidence, untrusted=True),
        ),
    )


def approve(req, policy=POLICY):
    return prepare_outbound(req, policy, approved_digest=None).digest


def test_secrets_are_redacted_in_exactly_the_approved_payload():
    req = request(f"aws_key={AWS}\npassword={PASSWORD}\nhost 192.0.2.10 port 443")
    digest = approve(req)
    decision = prepare_outbound(req, POLICY, approved_digest=digest)
    assert decision.allowed and decision.masked == 2
    sent = decision.request.messages[1].content
    assert AWS not in sent and PASSWORD not in sent and "192.0.2.10" in sent
    assert payload_digest(decision.request) == digest

    cloud = SpyCloud()
    sent_requests = []
    cloud.complete = lambda r, _orig=cloud.complete: (
        sent_requests.append(r),
        _orig(r),
    )[1]
    routed = ModelRouter(None, cloud, cloud_enabled=True).run(
        req, cloud_approved=True, policy=POLICY, approved_digest=digest
    )
    assert routed.mode is Mode.MODEL
    assert all(
        AWS not in m.content and PASSWORD not in m.content
        for m in sent_requests[0].messages
    )


@pytest.mark.parametrize(
    ("req", "policy", "reason"),
    [
        (request("x"), OutboundPolicy(), "cloud_not_allowed_by_policy"),
        (request("x", "restricted"), POLICY, "restricted_data"),
        (
            request("x", "confidential"),
            OutboundPolicy(cloud_allowed=True),
            "classification_above_policy",
        ),
        (request(f"blob {RANDOM}"), POLICY, "ambiguous_content_needs_review"),
    ],
)
def test_unauthorized_or_ambiguous_payloads_never_leave(req, policy, reason):
    decision = prepare_outbound(req, policy, approved_digest=approve(req, policy))
    assert (
        not decision.allowed and reason in decision.reasons and decision.request is None
    )
    cloud = SpyCloud()
    routed = ModelRouter(None, cloud, cloud_enabled=True).run(
        req, cloud_approved=True, policy=policy, approved_digest=approve(req, policy)
    )
    assert routed.mode is Mode.RULE_ONLY and cloud.calls == 0


def test_approval_must_match_the_exact_payload():
    req = request("host 192.0.2.10 port 443")
    assert (
        "preview_not_approved"
        in prepare_outbound(req, POLICY, approved_digest=None).reasons
    )
    other = approve(request("host 192.0.2.11 port 443"))
    assert (
        "approved_preview_differs"
        in prepare_outbound(req, POLICY, approved_digest=other).reasons
    )


def test_restricted_can_never_be_configured_as_allowed():
    with pytest.raises(ValueError):
        OutboundPolicy(cloud_allowed=True, max_classification="restricted")
