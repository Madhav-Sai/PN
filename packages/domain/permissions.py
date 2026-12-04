"""Permissions for currently exposed organization endpoints."""

from enum import StrEnum

from packages.domain.identity import MembershipRole


class Permission(StrEnum):
    READ_ORGANIZATION = "read_organization"
    LIST_MEMBERS = "list_members"
    CREATE_ENGAGEMENT_DRAFT = "create_engagement_draft"
    READ_ENGAGEMENT_DRAFT = "read_engagement_draft"
    CREATE_SCOPE_DRAFT = "create_scope_draft"
    READ_SCOPE_DRAFT = "read_scope_draft"
    DECIDE_SCOPE = "decide_scope"
    READ_SCOPE_AUTHORIZATION = "read_scope_authorization"
    DECIDE_APPROVAL = "decide_approval"
    READ_AUDIT = "read_audit"
    CONTROL_ENGAGEMENT = "control_engagement"
    EVALUATE_POLICY = "evaluate_policy"
    UPLOAD_ARTIFACT = "upload_artifact"
    READ_ARTIFACT = "read_artifact"
    IMPORT_ARTIFACT = "import_artifact"
    REDACT_ARTIFACT = "redact_artifact"
    DOWNLOAD_ARTIFACT = "download_artifact"
    READ_INVENTORY = "read_inventory"
    REVIEW_SCOPE = "review_scope"
    MANAGE_CHECKS = "manage_checks"
    READ_CHECKS = "read_checks"
    DRAFT_FINDING = "draft_finding"
    READ_FINDINGS = "read_findings"
    MERGE_FINDINGS = "merge_findings"
    REVIEW_FINDINGS = "review_findings"
    APPROVE_NOT_APPLICABLE = "approve_not_applicable"
    READ_RUNS = "read_runs"
    READ_AI_STATUS = "read_ai_status"
    CREATE_REPORT_SNAPSHOT = "create_report_snapshot"
    READ_REPORTS = "read_reports"
    RELEASE_REPORT = "release_report"
    EXPORT_REPORT = "export_report"
    REQUEST_DELETION = "request_deletion"
    READ_DELETION_REQUESTS = "read_deletion_requests"
    DECIDE_DELETION = "decide_deletion"
    MANAGE_LEGAL_HOLDS = "manage_legal_holds"
    SET_RETENTION = "set_retention"
    REVOKE_ARTIFACT = "revoke_artifact"


ROLE_PERMISSIONS = {
    MembershipRole.OWNER: frozenset(
        {
            Permission.READ_ORGANIZATION,
            Permission.LIST_MEMBERS,
            Permission.READ_AUDIT,
            Permission.READ_AI_STATUS,
            Permission.READ_DELETION_REQUESTS,
            Permission.DECIDE_DELETION,
            Permission.MANAGE_LEGAL_HOLDS,
            Permission.SET_RETENTION,
        }
    ),
    MembershipRole.LEAD: frozenset(
        {
            Permission.READ_ORGANIZATION,
            Permission.CREATE_ENGAGEMENT_DRAFT,
            Permission.READ_ENGAGEMENT_DRAFT,
            Permission.CREATE_SCOPE_DRAFT,
            Permission.READ_SCOPE_DRAFT,
            Permission.DECIDE_SCOPE,
            Permission.READ_SCOPE_AUTHORIZATION,
            Permission.CONTROL_ENGAGEMENT,
            Permission.EVALUATE_POLICY,
            Permission.UPLOAD_ARTIFACT,
            Permission.READ_ARTIFACT,
            Permission.IMPORT_ARTIFACT,
            Permission.REDACT_ARTIFACT,
            Permission.DOWNLOAD_ARTIFACT,
            Permission.READ_INVENTORY,
            Permission.REVIEW_SCOPE,
            Permission.MANAGE_CHECKS,
            Permission.READ_CHECKS,
            Permission.DRAFT_FINDING,
            Permission.READ_FINDINGS,
            Permission.MERGE_FINDINGS,
            Permission.READ_RUNS,
            Permission.READ_AI_STATUS,
            Permission.CREATE_REPORT_SNAPSHOT,
            Permission.READ_REPORTS,
            Permission.EXPORT_REPORT,
            Permission.REQUEST_DELETION,
            Permission.READ_DELETION_REQUESTS,
            Permission.REVOKE_ARTIFACT,
        }
    ),
    MembershipRole.ANALYST: frozenset({Permission.READ_ORGANIZATION}),
    MembershipRole.REVIEWER: frozenset(
        {
            Permission.READ_ORGANIZATION,
            Permission.DECIDE_APPROVAL,
            Permission.READ_FINDINGS,
            Permission.REVIEW_FINDINGS,
            Permission.APPROVE_NOT_APPLICABLE,
            Permission.READ_ARTIFACT,
            Permission.READ_REPORTS,
            Permission.RELEASE_REPORT,
        }
    ),
    MembershipRole.CLIENT: frozenset(),
}


def permits(role: MembershipRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
