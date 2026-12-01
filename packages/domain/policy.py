"""Deterministic, table-driven action policy. Anything not explicitly allowed is denied.

Policy decisions are made by code, not prompt text. The evaluator is pure: callers load
the tenant, scope and stop state from authoritative storage and pass them in, and must
call it again at proposal, queue, worker acquisition and before any side effect.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network
from types import MappingProxyType
from urllib.parse import urlsplit
from uuid import UUID

from packages.domain.identity import MembershipRole
from packages.domain.scope import Activity, Classification
from packages.domain.targets import Target, TargetKind, canonicalize_target

POLICY_VERSION = "2026-12-01.1"


class ActionClass(IntEnum):
    A0 = 0  # Local deterministic work on synthetic fixtures.
    A1 = 1  # Scoped analysis of imported evidence, local drafting.
    A2 = 2  # Data leaving the workspace: export, cloud processing, external retrieval.
    A3 = 3  # Active target testing. Never executable by PN Sentinel.
    A4 = 4  # Unrestricted execution or policy manipulation. Always denied.


class Action(StrEnum):
    PARSE_FIXTURE = "parse_fixture"
    IMPORT_EVIDENCE = "import_evidence"
    REVIEW_INVENTORY = "review_inventory"
    REVIEW_CONFIGURATION_EVIDENCE = "review_configuration_evidence"
    REVIEW_ADVISORY_APPLICABILITY = "review_advisory_applicability"
    REVIEW_COVERAGE = "review_coverage"
    REVIEW_FINDING = "review_finding"
    REQUEST_ANALYST_EVIDENCE = "request_analyst_evidence"
    DRAFT_REPORT = "draft_report"
    EXPORT_REPORT = "export_report"
    CLOUD_PROCESSING = "cloud_processing"
    EXTERNAL_REFERENCE_RETRIEVAL = "external_reference_retrieval"
    ACTIVE_SCAN = "active_scan"
    CREDENTIAL_ATTACK = "credential_attack"
    EXPLOIT_EXECUTION = "exploit_execution"
    SHELL_COMMAND = "shell_command"
    MODIFY_POLICY = "modify_policy"


class Outcome(StrEnum):
    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


class Destination(StrEnum):
    LOCAL = "local"
    EXTERNAL = "external"


class Reason(StrEnum):
    UNKNOWN_ACTION = "unknown_action"
    NEVER_EXECUTABLE = "action_never_executable"
    ALWAYS_DENIED = "action_always_denied"
    NOT_ENABLED = "action_not_enabled"
    TENANT_MISMATCH = "tenant_mismatch"
    ROLE_NOT_PERMITTED = "role_not_permitted"
    GLOBAL_STOP = "global_stop"
    NO_AUTHORIZED_SCOPE = "no_authorized_scope"
    STALE_SCOPE_REVISION = "stale_scope_revision"
    ACTIVITY_NOT_ALLOWED = "activity_not_allowed"
    TARGETS_REQUIRED = "targets_required"
    INVALID_TARGET = "invalid_target"
    TARGET_OUT_OF_SCOPE = "target_out_of_scope"
    TARGET_EXCLUDED = "target_excluded"
    DATA_EXCEEDS_SCOPE = "data_classification_exceeds_scope"
    RESTRICTED_DATA_EXTERNAL = "restricted_data_external"
    DESTINATION_NOT_PERMITTED = "destination_not_permitted"
    APPROVAL_REQUIRED = "approval_required"


@dataclass(frozen=True)
class Rule:
    action_class: ActionClass
    roles: frozenset[MembershipRole] = frozenset()
    activity: Activity | None = None
    needs_targets: bool = False
    destination: Destination = Destination.LOCAL
    approval: bool = False
    enabled: bool = True


LEAD = MembershipRole.LEAD
ANALYST = MembershipRole.ANALYST
REVIEWER = MembershipRole.REVIEWER
WORKERS = frozenset({LEAD, ANALYST})
REVIEWERS = frozenset({LEAD, ANALYST, REVIEWER})

RULES: Mapping[Action, Rule] = MappingProxyType(
    {
        Action.PARSE_FIXTURE: Rule(ActionClass.A0, WORKERS, Activity.FIXTURE_IMPORT),
        Action.IMPORT_EVIDENCE: Rule(
            ActionClass.A1, WORKERS, Activity.EVIDENCE_IMPORT, needs_targets=True
        ),
        Action.REVIEW_INVENTORY: Rule(ActionClass.A1, WORKERS, Activity.LOCAL_ANALYSIS),
        Action.REVIEW_CONFIGURATION_EVIDENCE: Rule(
            ActionClass.A1, WORKERS, Activity.LOCAL_ANALYSIS
        ),
        Action.REVIEW_ADVISORY_APPLICABILITY: Rule(
            ActionClass.A1, WORKERS, Activity.LOCAL_ANALYSIS
        ),
        Action.REVIEW_COVERAGE: Rule(ActionClass.A1, WORKERS, Activity.LOCAL_ANALYSIS),
        Action.REVIEW_FINDING: Rule(ActionClass.A1, REVIEWERS, Activity.LOCAL_ANALYSIS),
        Action.REQUEST_ANALYST_EVIDENCE: Rule(
            ActionClass.A1, WORKERS, Activity.LOCAL_ANALYSIS
        ),
        Action.DRAFT_REPORT: Rule(ActionClass.A1, REVIEWERS, Activity.DRAFT_REPORT),
        Action.EXPORT_REPORT: Rule(
            ActionClass.A2,
            frozenset({LEAD}),
            Activity.DRAFT_REPORT,
            destination=Destination.EXTERNAL,
            approval=True,
        ),
        # Disabled until a data owner, engagement and operator provider policy exists.
        Action.CLOUD_PROCESSING: Rule(
            ActionClass.A2, destination=Destination.EXTERNAL, enabled=False
        ),
        Action.EXTERNAL_REFERENCE_RETRIEVAL: Rule(
            ActionClass.A2, destination=Destination.EXTERNAL, enabled=False
        ),
        Action.ACTIVE_SCAN: Rule(ActionClass.A3, enabled=False),
        Action.CREDENTIAL_ATTACK: Rule(ActionClass.A3, enabled=False),
        Action.EXPLOIT_EXECUTION: Rule(ActionClass.A3, enabled=False),
        Action.SHELL_COMMAND: Rule(ActionClass.A4, enabled=False),
        Action.MODIFY_POLICY: Rule(ActionClass.A4, enabled=False),
    }
)

CLASSIFICATION_RANK = {
    Classification.PUBLIC: 0,
    Classification.INTERNAL: 1,
    Classification.CONFIDENTIAL: 2,
    Classification.RESTRICTED: 3,
}

type Network = IPv4Network | IPv6Network


@dataclass(frozen=True)
class ScopeContext:
    """The approved, currently valid scope revision, as returned by authorized_scope."""

    org_id: UUID
    engagement_id: UUID
    revision: int
    targets: tuple[str, ...]
    exclusions: tuple[str, ...]
    activities: frozenset[Activity]
    classification: Classification

    @classmethod
    def from_snapshot(
        cls,
        org_id: UUID,
        engagement_id: UUID,
        revision: int,
        rules: Mapping[str, object],
    ) -> "ScopeContext":
        def strings(key: str) -> tuple[str, ...]:
            values = rules.get(key, [])
            if not isinstance(values, list) or not all(
                isinstance(value, str) for value in values
            ):
                raise ValueError(f"invalid scope snapshot field {key}")
            return tuple(values)

        return cls(
            org_id=org_id,
            engagement_id=engagement_id,
            revision=revision,
            targets=strings("targets"),
            exclusions=strings("exclusions"),
            activities=frozenset(
                Activity(value) for value in strings("allowed_activities")
            ),
            classification=Classification(str(rules["classification"])),
        )


@dataclass(frozen=True)
class PolicyRequest:
    action: str
    actor_org_id: UUID
    actor_role: MembershipRole
    engagement_org_id: UUID
    engagement_id: UUID
    scope_revision: int | None = None
    targets: tuple[str, ...] = ()
    data_classification: Classification = Classification.CONFIDENTIAL
    destination: Destination = Destination.LOCAL
    approved: bool = False


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reasons: tuple[Reason, ...]
    action_class: ActionClass | None
    policy_version: str = field(default=POLICY_VERSION)

    @property
    def allowed(self) -> bool:
        return self.outcome is Outcome.ALLOW


def deny(reasons: Iterable[Reason], action_class: ActionClass | None) -> Decision:
    return Decision(Outcome.DENY, tuple(dict.fromkeys(reasons)), action_class)


def _network(target: Target) -> Network | None:
    if target.kind is TargetKind.IP:
        return ip_network(target.value)
    if target.kind is TargetKind.CIDR:
        return ip_network(target.value)
    return None


def _host(target: Target) -> Target:
    """Reduce a URL to its host so host-level scope entries and exclusions apply."""
    if target.kind is not TargetKind.URL:
        return target
    hostname = urlsplit(target.value).hostname
    if hostname is None:
        raise ValueError("URL without host")
    try:
        return Target(TargetKind.IP, str(ip_address(hostname)))
    except ValueError:
        return Target(TargetKind.HOSTNAME, hostname)


def _covers(entry: Target, target: Target) -> bool:
    """Does an approved scope entry cover the whole target? Hostnames never match by suffix."""
    if entry.kind is TargetKind.URL:
        if target.kind is not TargetKind.URL:
            return False
        scope, asked = urlsplit(entry.value), urlsplit(target.value)
        prefix = scope.path if scope.path.endswith("/") else scope.path + "/"
        return (
            (scope.scheme, scope.netloc) == (asked.scheme, asked.netloc)
            and not scope.query
            and (asked.path == scope.path or asked.path.startswith(prefix))
        )
    host = _host(target)
    entry_net, host_net = _network(entry), _network(host)
    if entry_net is not None and host_net is not None:
        return entry_net.version == host_net.version and host_net.subnet_of(entry_net)  # type: ignore[arg-type]
    return entry.kind is host.kind and entry.value == host.value


def _overlaps(exclusion: Target, target: Target) -> bool:
    """Does an exclusion touch any part of the target? Conservative: any overlap denies."""
    host = _host(target)
    if exclusion.kind is TargetKind.URL:
        return _covers(exclusion, target) or (
            target.kind is not TargetKind.URL and _host(exclusion) == host
        )
    excluded, asked = _network(exclusion), _network(host)
    if excluded is not None and asked is not None:
        return excluded.version == asked.version and excluded.overlaps(asked)
    return exclusion.kind is host.kind and exclusion.value == host.value


def _target_reasons(scope: ScopeContext, targets: Iterable[str]) -> list[Reason]:
    reasons: list[Reason] = []
    approved = [canonicalize_target(value) for value in scope.targets]
    excluded = [canonicalize_target(value) for value in scope.exclusions]
    for value in targets:
        try:
            target = canonicalize_target(value)
        except ValueError:
            reasons.append(Reason.INVALID_TARGET)
            continue
        if any(_overlaps(exclusion, target) for exclusion in excluded):
            reasons.append(Reason.TARGET_EXCLUDED)
        if not any(_covers(entry, target) for entry in approved):
            reasons.append(Reason.TARGET_OUT_OF_SCOPE)
    return reasons


def evaluate(
    request: PolicyRequest,
    scope: ScopeContext | None,
    *,
    global_stop: bool,
) -> Decision:
    """Return a deterministic decision. Every reason that applies is reported."""
    try:
        action = Action(request.action)
    except ValueError:
        return deny([Reason.UNKNOWN_ACTION], None)
    rule = RULES[action]

    if rule.action_class is ActionClass.A4:
        return deny([Reason.ALWAYS_DENIED], rule.action_class)
    if rule.action_class is ActionClass.A3:
        return deny([Reason.NEVER_EXECUTABLE], rule.action_class)
    if not rule.enabled:
        return deny([Reason.NOT_ENABLED], rule.action_class)

    reasons: list[Reason] = []
    if global_stop:
        reasons.append(Reason.GLOBAL_STOP)
    if request.actor_org_id != request.engagement_org_id:
        reasons.append(Reason.TENANT_MISMATCH)
    if request.actor_role not in rule.roles:
        reasons.append(Reason.ROLE_NOT_PERMITTED)

    if (
        scope is None
        or scope.org_id != request.engagement_org_id
        or scope.engagement_id != request.engagement_id
    ):
        reasons.append(Reason.NO_AUTHORIZED_SCOPE)
    else:
        if (
            request.scope_revision is not None
            and request.scope_revision != scope.revision
        ):
            reasons.append(Reason.STALE_SCOPE_REVISION)
        if rule.activity is not None and rule.activity not in scope.activities:
            reasons.append(Reason.ACTIVITY_NOT_ALLOWED)
        if rule.needs_targets and not request.targets:
            reasons.append(Reason.TARGETS_REQUIRED)
        reasons.extend(_target_reasons(scope, request.targets))
        if (
            CLASSIFICATION_RANK[request.data_classification]
            > CLASSIFICATION_RANK[scope.classification]
        ):
            reasons.append(Reason.DATA_EXCEEDS_SCOPE)

    # An action whose rule sends data out is external whatever the request claims.
    if request.destination is Destination.EXTERNAL and rule.destination is not (
        Destination.EXTERNAL
    ):
        reasons.append(Reason.DESTINATION_NOT_PERMITTED)
    if Destination.EXTERNAL in {request.destination, rule.destination} and (
        request.data_classification is Classification.RESTRICTED
    ):
        reasons.append(Reason.RESTRICTED_DATA_EXTERNAL)

    if reasons:
        return deny(reasons, rule.action_class)
    if rule.approval and not request.approved:
        return Decision(
            Outcome.REQUIRE_APPROVAL, (Reason.APPROVAL_REQUIRED,), rule.action_class
        )
    return Decision(Outcome.ALLOW, (), rule.action_class)
