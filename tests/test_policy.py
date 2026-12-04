from dataclasses import replace
from uuid import UUID

import pytest
from pydantic import ValidationError

from packages.domain.identity import MembershipRole
from packages.domain.policy import (
    RULES,
    Action,
    ActionClass,
    Destination,
    Outcome,
    PolicyRequest,
    Reason,
    ScopeContext,
    evaluate,
)
from packages.domain.scope import Activity, Classification, RulesOfEngagement

ORG = UUID("00000000-0000-4000-8000-000000000001")
OTHER_ORG = UUID("00000000-0000-4000-8000-000000000002")
ENGAGEMENT = UUID("00000000-0000-4000-8000-0000000000e1")
OTHER_ENGAGEMENT = UUID("00000000-0000-4000-8000-0000000000e2")

SCOPE = ScopeContext(
    org_id=ORG,
    engagement_id=ENGAGEMENT,
    revision=3,
    targets=(
        "192.0.2.0/24",
        "2001:db8::/48",
        "review.example.test",
        "https://app.example.test/portal",
    ),
    exclusions=("192.0.2.10", "https://app.example.test/portal/admin"),
    activities=frozenset(Activity),
    classification=Classification.CONFIDENTIAL,
)


def request(action, role=MembershipRole.ANALYST, **changes):
    base = PolicyRequest(
        action=action,
        actor_org_id=ORG,
        actor_role=role,
        engagement_org_id=ORG,
        engagement_id=ENGAGEMENT,
        scope_revision=3,
        targets=("192.0.2.20",) if action == Action.IMPORT_EVIDENCE else (),
    )
    return replace(base, **changes)


def decide(req, scope=SCOPE, global_stop=False):
    return evaluate(req, scope, global_stop=global_stop)


CASES = [
    # (id, request, scope, global_stop, outcome, reasons)
    ("fixture-ok", request(Action.PARSE_FIXTURE), SCOPE, False, Outcome.ALLOW, ()),
    ("import-ok", request(Action.IMPORT_EVIDENCE), SCOPE, False, Outcome.ALLOW, ()),
    (
        "review-ok",
        request(Action.REVIEW_FINDING, MembershipRole.REVIEWER),
        SCOPE,
        False,
        Outcome.ALLOW,
        (),
    ),
    (
        "unknown",
        request("run_nmap"),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.UNKNOWN_ACTION,),
    ),
    ("empty-action", request(""), SCOPE, False, Outcome.DENY, (Reason.UNKNOWN_ACTION,)),
    (
        "active-scan",
        request(Action.ACTIVE_SCAN, MembershipRole.LEAD),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.NEVER_EXECUTABLE,),
    ),
    (
        "exploit",
        request(Action.EXPLOIT_EXECUTION, MembershipRole.LEAD, approved=True),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.NEVER_EXECUTABLE,),
    ),
    (
        "shell",
        request(Action.SHELL_COMMAND, MembershipRole.LEAD, approved=True),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.ALWAYS_DENIED,),
    ),
    (
        "policy-change",
        request(Action.MODIFY_POLICY, MembershipRole.OWNER),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.ALWAYS_DENIED,),
    ),
    (
        "cloud-disabled",
        request(Action.CLOUD_PROCESSING, MembershipRole.LEAD, approved=True),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.NOT_ENABLED,),
    ),
    (
        "client-role",
        request(Action.PARSE_FIXTURE, MembershipRole.CLIENT),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.ROLE_NOT_PERMITTED,),
    ),
    (
        "owner-not-analyst",
        request(Action.IMPORT_EVIDENCE, MembershipRole.OWNER),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.ROLE_NOT_PERMITTED,),
    ),
    (
        "reviewer-cannot-import",
        request(Action.IMPORT_EVIDENCE, MembershipRole.REVIEWER),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.ROLE_NOT_PERMITTED,),
    ),
    (
        "tenant",
        request(Action.PARSE_FIXTURE, actor_org_id=OTHER_ORG),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.TENANT_MISMATCH,),
    ),
    (
        "no-scope",
        request(Action.PARSE_FIXTURE),
        None,
        False,
        Outcome.DENY,
        (Reason.NO_AUTHORIZED_SCOPE,),
    ),
    (
        "other-engagement-scope",
        request(Action.PARSE_FIXTURE, engagement_id=OTHER_ENGAGEMENT),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.NO_AUTHORIZED_SCOPE,),
    ),
    (
        "other-tenant-scope",
        request(Action.PARSE_FIXTURE),
        replace(SCOPE, org_id=OTHER_ORG),
        False,
        Outcome.DENY,
        (Reason.NO_AUTHORIZED_SCOPE,),
    ),
    (
        "stale-revision",
        request(Action.PARSE_FIXTURE, scope_revision=2),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.STALE_SCOPE_REVISION,),
    ),
    (
        "global-stop",
        request(Action.PARSE_FIXTURE),
        SCOPE,
        True,
        Outcome.DENY,
        (Reason.GLOBAL_STOP,),
    ),
    (
        "activity",
        request(Action.IMPORT_EVIDENCE),
        replace(SCOPE, activities=frozenset({Activity.FIXTURE_IMPORT})),
        False,
        Outcome.DENY,
        (Reason.ACTIVITY_NOT_ALLOWED,),
    ),
    (
        "import-needs-targets",
        request(Action.IMPORT_EVIDENCE, targets=()),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.TARGETS_REQUIRED,),
    ),
    (
        "data-above-scope",
        request(Action.PARSE_FIXTURE, data_classification=Classification.RESTRICTED),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.DATA_EXCEEDS_SCOPE,),
    ),
    (
        "local-action-external",
        request(Action.REVIEW_INVENTORY, destination=Destination.EXTERNAL),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.DESTINATION_NOT_PERMITTED,),
    ),
    (
        "export-needs-approval",
        request(Action.EXPORT_REPORT, MembershipRole.LEAD),
        SCOPE,
        False,
        Outcome.REQUIRE_APPROVAL,
        (Reason.APPROVAL_REQUIRED,),
    ),
    (
        "export-approved",
        request(Action.EXPORT_REPORT, MembershipRole.LEAD, approved=True),
        SCOPE,
        False,
        Outcome.ALLOW,
        (),
    ),
    (
        "export-restricted-even-approved",
        request(
            Action.EXPORT_REPORT,
            MembershipRole.LEAD,
            approved=True,
            data_classification=Classification.RESTRICTED,
        ),
        replace(SCOPE, classification=Classification.RESTRICTED),
        False,
        Outcome.DENY,
        (Reason.RESTRICTED_DATA_EXTERNAL,),
    ),
    (
        "export-cannot-claim-local",
        request(
            Action.EXPORT_REPORT,
            MembershipRole.LEAD,
            approved=True,
            destination=Destination.LOCAL,
            data_classification=Classification.RESTRICTED,
        ),
        replace(SCOPE, classification=Classification.RESTRICTED),
        False,
        Outcome.DENY,
        (Reason.RESTRICTED_DATA_EXTERNAL,),
    ),
    (
        "analyst-cannot-export",
        request(Action.EXPORT_REPORT, approved=True),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.ROLE_NOT_PERMITTED,),
    ),
    (
        "approval-does-not-cure-denial",
        request(Action.PARSE_FIXTURE, MembershipRole.CLIENT, approved=True),
        SCOPE,
        False,
        Outcome.DENY,
        (Reason.ROLE_NOT_PERMITTED,),
    ),
    (
        "every-reason-reported",
        request(
            Action.IMPORT_EVIDENCE,
            MembershipRole.CLIENT,
            actor_org_id=OTHER_ORG,
            scope_revision=1,
            targets=("198.51.100.1",),
        ),
        SCOPE,
        True,
        Outcome.DENY,
        (
            Reason.GLOBAL_STOP,
            Reason.TENANT_MISMATCH,
            Reason.ROLE_NOT_PERMITTED,
            Reason.STALE_SCOPE_REVISION,
            Reason.TARGET_OUT_OF_SCOPE,
        ),
    ),
]


@pytest.mark.parametrize(
    ("req", "scope", "stop", "outcome", "reasons"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_policy_table(req, scope, stop, outcome, reasons):
    decision = decide(req, scope, stop)
    assert decision.outcome is outcome
    assert decision.reasons == reasons
    assert decision.allowed is (outcome is Outcome.ALLOW)


TARGETS = [
    ("192.0.2.20", ()),
    ("192.0.2.128/25", ()),
    ("192.0.2.10", (Reason.TARGET_EXCLUDED,)),
    ("192.0.2.0/28", (Reason.TARGET_EXCLUDED,)),
    ("192.0.2.0/23", (Reason.TARGET_EXCLUDED, Reason.TARGET_OUT_OF_SCOPE)),
    ("192.0.0.0/22", (Reason.TARGET_EXCLUDED, Reason.TARGET_OUT_OF_SCOPE)),
    ("198.51.100.1", (Reason.TARGET_OUT_OF_SCOPE,)),
    ("2001:db8:0:1::5", ()),
    ("2001:db8:1::5", (Reason.TARGET_OUT_OF_SCOPE,)),
    ("::ffff:192.0.2.20", (Reason.INVALID_TARGET,)),
    ("Review.Example.Test.", ()),
    ("api.review.example.test", (Reason.TARGET_OUT_OF_SCOPE,)),
    ("example.test", (Reason.TARGET_OUT_OF_SCOPE,)),
    ("https://review.example.test/anything", ()),
    ("http://192.0.2.20:8080/status", ()),
    ("http://192.0.2.10/", (Reason.TARGET_EXCLUDED,)),
    ("https://app.example.test/portal", ()),
    ("https://app.example.test/portal/users", ()),
    ("https://app.example.test/portal/admin/keys", (Reason.TARGET_EXCLUDED,)),
    ("https://app.example.test/portal-evil", (Reason.TARGET_OUT_OF_SCOPE,)),
    ("http://app.example.test/portal", (Reason.TARGET_OUT_OF_SCOPE,)),
    ("https://app.example.test:8443/portal", (Reason.TARGET_OUT_OF_SCOPE,)),
    ("app.example.test", (Reason.TARGET_EXCLUDED, Reason.TARGET_OUT_OF_SCOPE)),
    ("https://user:pw@review.example.test/", (Reason.INVALID_TARGET,)),
    ("ftp://review.example.test/", (Reason.INVALID_TARGET,)),
    ("0300.0.2.20", (Reason.INVALID_TARGET,)),
]


@pytest.mark.parametrize(("target", "reasons"), TARGETS)
def test_target_scope_matching(target, reasons):
    decision = decide(request(Action.IMPORT_EVIDENCE, targets=(target,)))
    assert decision.reasons == reasons
    assert decision.allowed is (not reasons)


def test_every_action_has_a_rule_and_only_a0_to_a2_can_ever_be_allowed():
    assert set(RULES) == set(Action)
    for action, rule in RULES.items():
        if rule.action_class >= ActionClass.A3:
            assert not rule.enabled
            for role in MembershipRole:
                decision = decide(request(action, role, approved=True))
                assert decision.outcome is Outcome.DENY, action


def test_policy_is_deterministic_and_versioned():
    req = request(Action.IMPORT_EVIDENCE, targets=("192.0.2.20", "198.51.100.1"))
    first, second = decide(req), decide(req)
    assert first == second
    assert first.policy_version


def test_scope_snapshot_round_trip_and_broad_ranges():
    rules = RulesOfEngagement.model_validate(
        {
            "authorization_reference": "SYNTHETIC",
            "emergency_contact": "Synthetic lead",
            "client_authorizer": "Synthetic client CISO",
            "authorization_signed_at": "2026-11-01T00:00:00Z",
            "starts_at": "2099-01-01T00:00:00Z",
            "expires_at": "2099-01-02T00:00:00Z",
            "targets": ["192.0.2.0/24", "10.0.0.0/8", "2001:db8::/32"],
            "exclusions": ["192.0.2.10"],
            "allowed_activities": ["evidence_import"],
            "retention_days": 7,
        }
    )
    scope = ScopeContext.from_snapshot(ORG, ENGAGEMENT, 1, rules.snapshot())
    assert scope.targets == ("10.0.0.0/8", "192.0.2.0/24", "2001:db8::/32")
    assert scope.activities == {Activity.EVIDENCE_IMPORT}
    assert scope.classification is Classification.CONFIDENTIAL

    for broad in ("0.0.0.0/0", "10.0.0.0/7", "::/0", "2001:db8::/31"):
        with pytest.raises(ValidationError, match="too broad"):
            RulesOfEngagement.model_validate(
                {**rules.model_dump(mode="json"), "targets": [broad]}
            )
    with pytest.raises(ValueError):
        ScopeContext.from_snapshot(ORG, ENGAGEMENT, 1, {"targets": "192.0.2.1"})
