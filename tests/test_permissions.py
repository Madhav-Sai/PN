"""Pin the role matrix so any widening is a deliberate, reviewed change."""

from packages.domain.identity import MembershipRole
from packages.domain.permissions import ROLE_PERMISSIONS, Permission, permits

EXPECTED = {
    # read_ai_status (M6-08): model health, budget and usage, read-only.
    MembershipRole.OWNER: {
        "read_organization",
        "list_members",
        "read_audit",
        "read_ai_status",
        # M7-09: retention policy, legal holds, deciding deletion requests (by ID;
        # the owner still cannot read engagements).
        "read_deletion_requests",
        "decide_deletion",
        "manage_legal_holds",
        "set_retention",
    },
    MembershipRole.LEAD: {
        "read_organization",
        "create_engagement_draft",
        "read_engagement_draft",
        "create_scope_draft",
        "read_scope_draft",
        "decide_scope",
        "read_scope_authorization",
        "control_engagement",
        "evaluate_policy",
        "upload_artifact",
        "read_artifact",
        "import_artifact",
        "redact_artifact",
        "download_artifact",
        "read_inventory",
        "review_scope",
        "manage_checks",
        "read_checks",
        "draft_finding",
        "read_findings",
        "merge_findings",
        "read_runs",
        "read_ai_status",
        # M6-09: report snapshots (create: lead; read: lead and reviewer).
        "create_report_snapshot",
        "read_reports",
        # M6-16: the lead sends a released report's drafts to the reporting tool.
        "export_report",
        # M7-09: the lead asks to delete their own closed engagement.
        "request_deletion",
        "read_deletion_requests",
        # H-09: the lead revokes evidence of their own engagement.
        "revoke_artifact",
    },
    MembershipRole.ANALYST: {"read_organization"},
    MembershipRole.REVIEWER: {
        "read_organization",
        "decide_approval",
        "read_findings",
        "review_findings",
        "approve_not_applicable",
        "read_artifact",
        "read_reports",
        # M6-13: only a reviewer releases a report.
        "release_report",
    },
    MembershipRole.CLIENT: set(),
}


def test_role_matrix_is_exactly_as_reviewed():
    assert set(ROLE_PERMISSIONS) == set(MembershipRole)
    for role, permissions in EXPECTED.items():
        assert {
            permission.value for permission in ROLE_PERMISSIONS[role]
        } == permissions
    for role in MembershipRole:
        for permission in Permission:
            assert permits(role, permission) is (permission.value in EXPECTED[role])


def test_every_permission_is_granted_to_someone_and_client_has_none():
    granted = set().union(*ROLE_PERMISSIONS.values())
    assert granted == set(Permission)
    assert ROLE_PERMISSIONS[MembershipRole.CLIENT] == frozenset()
