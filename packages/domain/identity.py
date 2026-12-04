"""Identifiers and lifecycle values used by the M1 security domain."""

from enum import StrEnum
from typing import Annotated, NewType
from uuid import RFC_4122, UUID

from pydantic import BeforeValidator


def parse_domain_id(value: object) -> UUID:
    """Accept UUID values and canonical UUID strings at schema boundaries."""
    if isinstance(value, UUID):
        identifier = value
    elif isinstance(value, str):
        identifier = UUID(value)
        if value.lower() != str(identifier):
            raise ValueError("expected a hyphenated UUID")
    else:
        raise ValueError("expected a UUID or UUID string")

    if identifier.variant != RFC_4122:
        raise ValueError("expected an RFC UUID")
    return identifier


OrganizationUUID = NewType("OrganizationUUID", UUID)
UserUUID = NewType("UserUUID", UUID)
EngagementUUID = NewType("EngagementUUID", UUID)
ScopeRevisionUUID = NewType("ScopeRevisionUUID", UUID)
ApprovalUUID = NewType("ApprovalUUID", UUID)
ArtifactUUID = NewType("ArtifactUUID", UUID)

type OrganizationId = Annotated[OrganizationUUID, BeforeValidator(parse_domain_id)]
type UserId = Annotated[UserUUID, BeforeValidator(parse_domain_id)]
type EngagementId = Annotated[EngagementUUID, BeforeValidator(parse_domain_id)]
type ScopeRevisionId = Annotated[ScopeRevisionUUID, BeforeValidator(parse_domain_id)]
type ApprovalId = Annotated[ApprovalUUID, BeforeValidator(parse_domain_id)]
type ArtifactId = Annotated[ArtifactUUID, BeforeValidator(parse_domain_id)]


class OrganizationStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class UserStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class MembershipRole(StrEnum):
    OWNER = "owner"
    LEAD = "lead"
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    CLIENT = "client"


class EngagementStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    STOPPED = "stopped"
    CLOSED = "closed"


class ScopeRevisionStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REVOKED = "revoked"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    GRANTED = "granted"
    REJECTED = "rejected"
    CONSUMED = "consumed"


class ArtifactState(StrEnum):
    QUARANTINED = "quarantined"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    REVOKED = "revoked"  # By the lead after the fact; never usable again (0063).


class ArtifactSource(StrEnum):
    UPLOAD = "upload"
    FIXTURE = "fixture"
    MANUAL = "manual"
    DERIVED = "derived"


class AssessmentType(StrEnum):
    NETWORK = "network"
