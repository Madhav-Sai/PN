"""Persistence models for organizations and human identities."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from packages.domain.identity import (
    ApprovalStatus,
    ApprovalUUID,
    ArtifactSource,
    ArtifactState,
    ArtifactUUID,
    AssessmentType,
    EngagementStatus,
    EngagementUUID,
    MembershipRole,
    OrganizationStatus,
    OrganizationUUID,
    ScopeRevisionStatus,
    ScopeRevisionUUID,
    UserStatus,
    UserUUID,
)


class Base(DeclarativeBase):
    metadata = MetaData(schema="sentinel")


def constrained_enum(enum_type: type[StrEnum], name: str) -> Enum:
    return Enum(
        enum_type,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


class Organization(Base):
    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="ck_organization_name_present"),
    )

    id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), primary_key=True, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(255))
    status: Mapped[OrganizationStatus] = mapped_column(
        constrained_enum(OrganizationStatus, "ck_organization_status"),
        server_default="active",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Days a closed engagement is kept; None keeps it until deleted on request (0060).
    retention_days: Mapped[int | None] = mapped_column(Integer())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("oidc_issuer", "oidc_subject", name="uq_user_oidc_identity"),
        CheckConstraint("btrim(oidc_issuer) <> ''", name="ck_user_oidc_issuer_present"),
        CheckConstraint(
            "char_length(oidc_subject) > 0 AND octet_length(oidc_subject) = char_length(oidc_subject)",
            name="ck_user_oidc_subject_ascii",
        ),
        CheckConstraint(
            "btrim(display_name) <> ''", name="ck_user_display_name_present"
        ),
    )

    id: Mapped[UserUUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    oidc_issuer: Mapped[str] = mapped_column(String(512))
    oidc_subject: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[UserStatus] = mapped_column(
        constrained_enum(UserStatus, "ck_user_status"), server_default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Membership(Base):
    __tablename__ = "memberships"

    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id"), primary_key=True
    )
    user_id: Mapped[UserUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id"), primary_key=True, index=True
    )
    role: Mapped[MembershipRole] = mapped_column(
        constrained_enum(MembershipRole, "ck_membership_role")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    state_hash: Mapped[str] = mapped_column(String(64))
    nonce: Mapped[str] = mapped_column(String(64))
    verifier: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    csrf_hash: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[UserUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id"), index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Engagement(Base):
    __tablename__ = "engagements"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "lead_id", "idempotency_key", name="uq_engagement_create_key"
        ),
        CheckConstraint("btrim(name) <> ''", name="ck_engagement_name_present"),
        UniqueConstraint("org_id", "id", name="uq_engagement_org_id"),
        CheckConstraint("version >= 1", name="ck_engagement_positive_version"),
    )

    id: Mapped[EngagementUUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    lead_id: Mapped[UserUUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    name: Mapped[str] = mapped_column(String(255))
    assessment_type: Mapped[AssessmentType] = mapped_column(
        constrained_enum(AssessmentType, "ck_engagement_assessment_type")
    )
    status: Mapped[EngagementStatus] = mapped_column(
        constrained_enum(EngagementStatus, "ck_engagement_status"),
        server_default="draft",
    )
    stop_flag: Mapped[bool] = mapped_column(Boolean(), server_default=false())
    version: Mapped[int] = mapped_column(Integer(), server_default="1")
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    stopped_by: Mapped[UserUUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stop_reason: Mapped[str | None] = mapped_column(String(500))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScopeRevision(Base):
    __tablename__ = "scope_revisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        UniqueConstraint(
            "org_id", "engagement_id", "revision", name="uq_scope_revision_number"
        ),
        UniqueConstraint(
            "org_id",
            "engagement_id",
            "idempotency_key",
            name="uq_scope_revision_create_key",
        ),
        UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_scope_revision_binding"
        ),
        CheckConstraint("revision >= 1", name="ck_scope_revision_positive"),
        CheckConstraint("expires_at > starts_at", name="ck_scope_revision_time_window"),
        CheckConstraint(
            "(status = 'draft' AND approved_by IS NULL AND approved_at IS NULL "
            "AND revoked_by IS NULL AND revoked_at IS NULL) OR "
            "(status = 'approved' AND approved_by IS NOT NULL AND approved_at IS NOT NULL "
            "AND revoked_by IS NULL AND revoked_at IS NULL) OR "
            "(status = 'revoked' AND approved_by IS NOT NULL AND approved_at IS NOT NULL "
            "AND revoked_by IS NOT NULL AND revoked_at IS NOT NULL)",
            name="ck_scope_revision_approval_metadata",
        ),
    )

    id: Mapped[ScopeRevisionUUID] = mapped_column(
        Uuid(), primary_key=True, default=uuid4
    )
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    revision: Mapped[int] = mapped_column(Integer())
    rules: Mapped[dict[str, object]] = mapped_column(JSONB())
    rules_hash: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    created_by: Mapped[UserUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[ScopeRevisionStatus] = mapped_column(
        constrained_enum(ScopeRevisionStatus, "ck_scope_revision_status"),
        server_default="draft",
    )
    approved_by: Mapped[UserUUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[UserUUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "scope_revision_id"],
            [
                "sentinel.scope_revisions.org_id",
                "sentinel.scope_revisions.engagement_id",
                "sentinel.scope_revisions.id",
            ],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "task_id"],
            [
                "sentinel.tasks.org_id",
                "sentinel.tasks.engagement_id",
                "sentinel.tasks.id",
            ],
            name="fk_approval_task",
            use_alter=True,
        ),
        UniqueConstraint(
            "org_id", "requested_by", "idempotency_key", name="uq_approval_request_key"
        ),
        Index(
            "ix_sentinel_approvals_engagement_status",
            "org_id",
            "engagement_id",
            "status",
        ),
    )

    id: Mapped[ApprovalUUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    scope_revision_id: Mapped[ScopeRevisionUUID] = mapped_column(Uuid())
    action: Mapped[str] = mapped_column(String(64))
    input_hash: Mapped[str] = mapped_column(String(64))
    input_summary: Mapped[str] = mapped_column(String(1200))
    requested_by: Mapped[UserUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    status: Mapped[ApprovalStatus] = mapped_column(
        constrained_enum(ApprovalStatus, "ck_approval_status"),
        server_default="pending",
    )
    decided_by: Mapped[UserUUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The task this approval was requested for (task approvals only); immutable.
    task_id: Mapped[UUID | None] = mapped_column(Uuid())


class AuditChainHead(Base):
    __tablename__ = "audit_chain_heads"

    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id"), primary_key=True
    )
    sequence: Mapped[int] = mapped_column(BigInteger())
    last_hash: Mapped[str] = mapped_column(String(64))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("org_id", "sequence", name="uq_audit_event_sequence"),
        Index("ix_sentinel_audit_events_time", "org_id", "event_time"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    sequence: Mapped[int] = mapped_column(BigInteger())
    actor_id: Mapped[UserUUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    action: Mapped[str] = mapped_column(String(64))
    object_type: Mapped[str] = mapped_column(String(64))
    object_id: Mapped[str] = mapped_column(String(128))
    object_revision: Mapped[int | None] = mapped_column(Integer())
    outcome: Mapped[str] = mapped_column(String(7))
    reason: Mapped[str | None] = mapped_column(String(500))
    correlation_id: Mapped[UUID] = mapped_column(Uuid())
    event_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    previous_hash: Mapped[str] = mapped_column(String(64))
    event_hash: Mapped[str] = mapped_column(String(64))


class GlobalControl(Base):
    __tablename__ = "global_controls"
    __table_args__ = (CheckConstraint("id = 1", name="ck_global_control_singleton"),)

    id: Mapped[int] = mapped_column(SmallInteger(), primary_key=True)
    stopped: Mapped[bool] = mapped_column(Boolean())
    reason: Mapped[str | None] = mapped_column(String(500))
    changed_by: Mapped[str] = mapped_column(String(128))
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class GlobalControlEvent(Base):
    __tablename__ = "global_control_events"

    id: Mapped[int] = mapped_column(
        BigInteger(), Identity(always=True), primary_key=True
    )
    stopped: Mapped[bool] = mapped_column(Boolean())
    reason: Mapped[str | None] = mapped_column(String(500))
    changed_by: Mapped[str] = mapped_column(String(128))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        UniqueConstraint("object_key", name="uq_artifact_object_key"),
        UniqueConstraint("org_id", "engagement_id", "id", name="uq_artifact_binding"),
        Index("ix_sentinel_artifacts_engagement", "org_id", "engagement_id", "state"),
        Index("ix_sentinel_artifacts_sha256", "org_id", "sha256"),
    )

    id: Mapped[ArtifactUUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger())
    media_type: Mapped[str] = mapped_column(String(127))
    object_key: Mapped[str] = mapped_column(String(101))
    classification: Mapped[str] = mapped_column(String(12))
    source: Mapped[ArtifactSource] = mapped_column(
        constrained_enum(ArtifactSource, "ck_artifact_source")
    )
    display_name: Mapped[str | None] = mapped_column(String(255))
    state: Mapped[ArtifactState] = mapped_column(
        constrained_enum(ArtifactState, "ck_artifact_state"),
        server_default="quarantined",
    )
    state_reason: Mapped[str | None] = mapped_column(String(500))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_by: Mapped[UserUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    revoked_by: Mapped[UserUUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        UniqueConstraint(
            "org_id",
            "engagement_id",
            "asset_type",
            "canonical_identifier",
            name="uq_asset_identity",
        ),
        UniqueConstraint("org_id", "engagement_id", "id", name="uq_asset_binding"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    asset_type: Mapped[str] = mapped_column(String(2))
    canonical_identifier: Mapped[str] = mapped_column(String(64))
    first_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    scope_status: Mapped[str] = mapped_column(String(12), server_default="unscoped")
    scope_review: Mapped[str] = mapped_column(String(12), server_default="pending")
    scope_revision_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.scope_revisions.id")
    )
    scope_valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scope_valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Observation(Base):
    __tablename__ = "observations"
    __table_args__ = (
        Index(
            "ix_sentinel_observations_service",
            "service_id",
            "observed_at",
            "created_at",
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        UniqueConstraint(
            "org_id",
            "engagement_id",
            "artifact_id",
            "source_observation_id",
            name="uq_observation_source",
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "service_id"],
            [
                "sentinel.services.org_id",
                "sentinel.services.engagement_id",
                "sentinel.services.id",
            ],
            name="fk_observation_service",
            use_alter=True,
        ),
        Index(
            "ix_sentinel_observations_asset",
            "org_id",
            "engagement_id",
            "asset_id",
            "observed_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    asset_id: Mapped[UUID] = mapped_column(Uuid())
    source_observation_id: Mapped[str] = mapped_column(String(128))
    parser: Mapped[str] = mapped_column(String(64))
    parser_version: Mapped[str] = mapped_column(String(32))
    protocol: Mapped[str] = mapped_column(String(4))
    port: Mapped[int] = mapped_column(Integer())
    state: Mapped[str | None] = mapped_column(String(64))
    service: Mapped[dict[str, object] | None] = mapped_column(JSONB())
    attributes: Mapped[dict[str, object] | None] = mapped_column(JSONB())
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locator: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    service_id: Mapped[UUID | None] = mapped_column(Uuid())


class AssetAlias(Base):
    __tablename__ = "asset_aliases"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        UniqueConstraint(
            "asset_id",
            "alias_type",
            "alias",
            "artifact_id",
            name="uq_asset_alias_source",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    asset_id: Mapped[UUID] = mapped_column(Uuid())
    alias_type: Mapped[str] = mapped_column(String(8))
    alias: Mapped[str] = mapped_column(String(253))
    artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    locator: Mapped[str] = mapped_column(String(256))
    confidence: Mapped[str] = mapped_column(String(6))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Service(Base):
    __tablename__ = "services"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        UniqueConstraint(
            "org_id",
            "engagement_id",
            "asset_id",
            "protocol",
            "port",
            name="uq_service_endpoint",
        ),
        UniqueConstraint("org_id", "engagement_id", "id", name="uq_service_binding"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    asset_id: Mapped[UUID] = mapped_column(Uuid())
    protocol: Mapped[str] = mapped_column(String(4))
    port: Mapped[int] = mapped_column(Integer())
    current_observation_id: Mapped[UUID | None] = mapped_column(
        Uuid(),
        ForeignKey(
            "sentinel.observations.id",
            name="fk_service_current_observation",
            use_alter=True,
        ),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Relationship(Base):
    __tablename__ = "relationships"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "from_asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "to_asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        UniqueConstraint(
            "from_asset_id",
            "to_asset_id",
            "relationship_type",
            "evidence",
            name="uq_relationship",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    from_asset_id: Mapped[UUID] = mapped_column(Uuid())
    to_asset_id: Mapped[UUID] = mapped_column(Uuid())
    relationship_type: Mapped[str] = mapped_column(String(16))
    evidence: Mapped[str] = mapped_column(String(253))
    artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    confidence: Mapped[str] = mapped_column(String(6))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ArtifactDerivative(Base):
    __tablename__ = "artifact_derivatives"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "original_artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "derived_artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        UniqueConstraint("derived_artifact_id", name="uq_derivative_once"),
        Index(
            "ix_sentinel_artifact_derivatives_original",
            "org_id",
            "original_artifact_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    original_artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    derived_artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    tool: Mapped[str] = mapped_column(String(64))
    tool_version: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(32))
    original_sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[UserUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    details: Mapped[dict[str, object] | None] = mapped_column(JSONB())


class DownloadGrant(Base):
    __tablename__ = "download_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
    )

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    user_id: Mapped[UserUUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportAttempt(Base):
    __tablename__ = "import_attempts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        Index(
            "ix_sentinel_import_attempts_artifact",
            "org_id",
            "artifact_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    adapter: Mapped[str] = mapped_column(String(64))
    parser_version: Mapped[str | None] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(18))
    detail: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[UserUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MethodologyCheck(Base):
    __tablename__ = "methodology_checks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "service_id"],
            [
                "sentinel.services.org_id",
                "sentinel.services.engagement_id",
                "sentinel.services.id",
            ],
        ),
        UniqueConstraint(
            "engagement_id",
            "catalog_name",
            "check_id",
            "asset_id",
            "service_id",
            name="uq_methodology_check_target",
            postgresql_nulls_not_distinct=True,
        ),
        UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_methodology_check_binding"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    catalog_name: Mapped[str] = mapped_column(String(64))
    catalog_version: Mapped[str] = mapped_column(String(16))
    catalog_sha256: Mapped[str] = mapped_column(String(64))
    check_id: Mapped[str] = mapped_column(String(32))
    check_version: Mapped[str] = mapped_column(String(16))
    asset_id: Mapped[UUID | None] = mapped_column(Uuid())
    service_id: Mapped[UUID | None] = mapped_column(Uuid())
    status: Mapped[str] = mapped_column(String(14), server_default="pending")
    rationale: Mapped[str | None] = mapped_column(String(2000))
    decided_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer(), server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    na_approved_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    na_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _bound(column: str, table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["org_id", "engagement_id", column],
        [
            f"sentinel.{table}.org_id",
            f"sentinel.{table}.engagement_id",
            f"sentinel.{table}.id",
        ],
    )


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        _bound("check_id", "methodology_checks"),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "duplicate_of"],
            [
                "sentinel.findings.org_id",
                "sentinel.findings.engagement_id",
                "sentinel.findings.id",
            ],
            name="fk_finding_duplicate_of",
        ),
        UniqueConstraint("org_id", "engagement_id", "id", name="uq_finding_binding"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    summary: Mapped[str] = mapped_column(String(4000))
    check_id: Mapped[UUID | None] = mapped_column(Uuid())
    cwe: Mapped[str | None] = mapped_column(String(16))
    origin: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(14), server_default="candidate")
    reviewed_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    review_reason: Mapped[str | None] = mapped_column(String(2000))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column(Integer(), server_default="1")
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    uncertainty: Mapped[str] = mapped_column(String(7), server_default="unknown")
    duplicate_of: Mapped[UUID | None] = mapped_column(Uuid())
    cvss_version: Mapped[str | None] = mapped_column(String(4))
    cvss_vector: Mapped[str | None] = mapped_column(String(64))
    cvss_score: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    cvss_severity: Mapped[str | None] = mapped_column(String(8))
    cvss_rationale: Mapped[str | None] = mapped_column(String(2000))
    cvss_calculator: Mapped[str | None] = mapped_column(String(32))


class FindingInstance(Base):
    __tablename__ = "finding_instances"
    __table_args__ = (
        _bound("finding_id", "findings"),
        _bound("asset_id", "assets"),
        _bound("service_id", "services"),
        UniqueConstraint(
            "finding_id",
            "asset_id",
            "service_id",
            name="uq_finding_instance",
            postgresql_nulls_not_distinct=True,
        ),
        UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_finding_instance_binding"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid())
    asset_id: Mapped[UUID] = mapped_column(Uuid())
    service_id: Mapped[UUID | None] = mapped_column(Uuid())
    instance_status: Mapped[str] = mapped_column(String(12), server_default="unknown")
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class EvidenceLink(Base):
    __tablename__ = "evidence_links"
    __table_args__ = (
        _bound("finding_id", "findings"),
        _bound("instance_id", "finding_instances"),
        _bound("artifact_id", "artifacts"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid())
    instance_id: Mapped[UUID | None] = mapped_column(Uuid())
    artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    observation_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.observations.id")
    )
    locator: Mapped[str] = mapped_column(String(256))
    relation: Mapped[str] = mapped_column(String(11))
    note: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class FindingValidation(Base):
    """An analyst's independent check of a finding (P-07). Append-only."""

    __tablename__ = "finding_validations"
    __table_args__ = (
        _bound("finding_id", "findings"),
        Index("ix_sentinel_finding_validations_finding", "finding_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid())
    evidence_link_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.evidence_links.id")
    )
    method: Mapped[str] = mapped_column(String(24))
    limitations: Mapped[str] = mapped_column(String(2000))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class FindingBusinessContext(Base):
    """Business context for a finding (P-08). Append-only; newest is current."""

    __tablename__ = "finding_business_contexts"
    __table_args__ = (
        _bound("finding_id", "findings"),
        Index("ix_sentinel_business_contexts_finding", "finding_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid())
    criticality: Mapped[str] = mapped_column(String(8))
    exposure: Mapped[str] = mapped_column(String(8))
    rationale: Mapped[str] = mapped_column(String(2000))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AdvisoryMatch(Base):
    __tablename__ = "advisory_matches"
    __table_args__ = (
        _bound("finding_id", "findings"),
        _bound("service_id", "services"),
        UniqueConstraint(
            "finding_id",
            "service_id",
            "advisory_id",
            "advisory_version",
            name="uq_advisory_match",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid())
    service_id: Mapped[UUID] = mapped_column(Uuid())
    advisory_id: Mapped[str] = mapped_column(String(24))
    advisory_version: Mapped[str] = mapped_column(String(16))
    basis: Mapped[str] = mapped_column(String(16))
    observed_product: Mapped[str | None] = mapped_column(String(200))
    observed_version: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class FindingRevision(Base):
    __tablename__ = "finding_revisions"
    __table_args__ = (
        _bound("finding_id", "findings"),
        UniqueConstraint("finding_id", "revision", name="uq_finding_revision"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger(), Identity(always=True), primary_key=True
    )
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid())
    revision: Mapped[int] = mapped_column(Integer())
    status: Mapped[str] = mapped_column(String(14))
    snapshot: Mapped[dict[str, object]] = mapped_column(JSONB())
    changed_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CheckEvidence(Base):
    __tablename__ = "check_evidence"
    __table_args__ = (
        _bound("check_id", "methodology_checks"),
        _bound("artifact_id", "artifacts"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    check_id: Mapped[UUID] = mapped_column(Uuid())
    artifact_id: Mapped[ArtifactUUID] = mapped_column(Uuid())
    observation_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.observations.id")
    )
    locator: Mapped[str] = mapped_column(String(256))
    note: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OrgBudget(Base):
    __tablename__ = "org_budgets"
    __table_args__ = (
        CheckConstraint("monthly_limit_inr >= 0", name="ck_budget_limit"),
    )

    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id"), primary_key=True
    )
    monthly_limit_inr: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), server_default="0"
    )


class BudgetReservation(Base):
    __tablename__ = "budget_reservations"
    __table_args__ = (
        Index("ix_sentinel_budget_reservations_period", "org_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    engagement_id: Mapped[UUID | None] = mapped_column(Uuid())
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    purpose: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(9), server_default="reserved")
    actual_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelUsage(Base):
    __tablename__ = "model_usage"
    __table_args__ = (
        Index("ix_sentinel_model_usage_period", "org_id", "created_at"),
        Index(
            "ix_sentinel_model_usage_run",
            "run_id",
            postgresql_where="run_id IS NOT NULL",
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "run_id"],
            ["sentinel.runs.org_id", "sentinel.runs.engagement_id", "sentinel.runs.id"],
            name="fk_model_usage_run",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    engagement_id: Mapped[UUID | None] = mapped_column(Uuid())
    task: Mapped[str] = mapped_column(String(32))
    prompt_version: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120))
    local: Mapped[bool] = mapped_column(Boolean())
    mode: Mapped[str] = mapped_column(String(9))
    outcome: Mapped[str] = mapped_column(String(32))
    input_tokens: Mapped[int] = mapped_column(Integer())
    output_tokens: Mapped[int] = mapped_column(Integer())
    latency_ms: Mapped[int] = mapped_column(Integer())
    cost_inr: Mapped[Decimal] = mapped_column(Numeric(12, 4), server_default="0")
    cost_basis: Mapped[str] = mapped_column(String(8))
    reservation_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.budget_reservations.id")
    )
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    run_id: Mapped[UUID | None] = mapped_column(Uuid())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint(
            "namespace",
            "org_id",
            "source_name",
            "version",
            name="uq_knowledge_document_version",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    namespace: Mapped[str] = mapped_column(String(7))
    org_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    title: Mapped[str] = mapped_column(String(300))
    source_name: Mapped[str] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(2048))
    version: Mapped[str] = mapped_column(String(64))
    license: Mapped[str] = mapped_column(String(200))
    published_at: Mapped[date | None] = mapped_column(Date())
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    content_sha256: Mapped[str] = mapped_column(String(64))
    classification: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(8), server_default="draft")
    approved_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_knowledge_chunk_index"),
        UniqueConstraint("document_id", "anchor", name="uq_knowledge_chunk_anchor"),
        Index(
            "ix_sentinel_knowledge_chunks_search",
            "search",
            postgresql_using="gin",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.knowledge_documents.id")
    )
    chunk_index: Mapped[int] = mapped_column(Integer())
    anchor: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(String(8000))
    text_sha256: Mapped[str] = mapped_column(String(64))
    search: Mapped[str] = mapped_column(
        TSVECTOR(), Computed("to_tsvector('english', text)", persisted=True)
    )


class Xid8(UserDefinedType[int]):
    """A 64-bit transaction id (`pg_current_xact_id()`), read as text and compared in
    SQL."""

    cache_ok = True

    def get_col_spec(self, **_: object) -> str:
        return "xid8"


class Vector(UserDefinedType[list[float]]):
    """pgvector column type; values are bound as text literals and cast in SQL."""

    cache_ok = True

    def __init__(self, dimensions: int | None = None) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **_: object) -> str:
        return "vector" if self.dimensions is None else f"vector({self.dimensions})"


class EmbeddingVersion(Base):
    __tablename__ = "embedding_versions"
    __table_args__ = (
        Index(
            "uq_embedding_version_active",
            "state",
            unique=True,
            postgresql_where="state = 'active'",
        ),
    )

    model_version: Mapped[str] = mapped_column(String(80), primary_key=True)
    dimensions: Mapped[int] = mapped_column(Integer())
    state: Mapped[str] = mapped_column(String(8), server_default="building")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KnowledgeEmbedding(Base):
    __tablename__ = "knowledge_embeddings"

    chunk_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.knowledge_chunks.id"), primary_key=True
    )
    model_version: Mapped[str] = mapped_column(
        String(80),
        ForeignKey(
            "sentinel.embedding_versions.model_version",
            name="fk_knowledge_embedding_version",
        ),
        primary_key=True,
    )
    embedding: Mapped[list[float]] = mapped_column(Vector())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RunTransitionRule(Base):
    __tablename__ = "run_transition_rules"

    from_state: Mapped[str] = mapped_column(String(20), primary_key=True)
    to_state: Mapped[str] = mapped_column(String(20), primary_key=True)


class TaskTransitionRule(Base):
    __tablename__ = "task_transition_rules"

    from_state: Mapped[str] = mapped_column(String(20), primary_key=True)
    to_state: Mapped[str] = mapped_column(String(20), primary_key=True)


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        UniqueConstraint("org_id", "engagement_id", "id", name="uq_run_bound"),
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
            name="fk_run_engagement",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    state: Mapped[str] = mapped_column(String(20), server_default="created")
    state_reason: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(Integer(), server_default="1")
    purpose: Mapped[str] = mapped_column(String(200))
    scope_revision: Mapped[int | None] = mapped_column(Integer())
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("org_id", "engagement_id", "id", name="uq_task_bound"),
        UniqueConstraint("run_id", "task_type", "input_hash", name="uq_task_input"),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "run_id"],
            ["sentinel.runs.org_id", "sentinel.runs.engagement_id", "sentinel.runs.id"],
            name="fk_task_run",
        ),
        Index("ix_sentinel_tasks_run_state", "run_id", "state"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    run_id: Mapped[UUID] = mapped_column(Uuid())
    task_type: Mapped[str] = mapped_column(String(40))
    input: Mapped[dict[str, object]] = mapped_column(JSONB())
    input_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(20), server_default="proposed")
    state_reason: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(Integer(), server_default="1")
    superseded_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.tasks.id")
    )
    scope_revision: Mapped[int | None] = mapped_column(Integer())
    approval_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.approvals.id")
    )
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LifecycleEvent(Base):
    __tablename__ = "lifecycle_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
            name="fk_lifecycle_engagement",
        ),
        Index("ix_sentinel_lifecycle_object", "object_id", "id"),
        Index("ix_sentinel_lifecycle_run", "run_id", "txid", "id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger(), Identity(always=True), primary_key=True
    )
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    run_id: Mapped[UUID] = mapped_column(Uuid())
    txid: Mapped[int] = mapped_column(Xid8(), server_default=func.pg_current_xact_id())
    object_type: Mapped[str] = mapped_column(String(4))
    object_id: Mapped[UUID] = mapped_column(Uuid())
    from_state: Mapped[str | None] = mapped_column(String(20))
    to_state: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(Integer())
    actor_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class JobOutbox(Base):
    __tablename__ = "job_outbox"
    __table_args__ = (
        UniqueConstraint("task_id", "task_version", name="uq_job_outbox_task_version"),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "task_id"],
            [
                "sentinel.tasks.org_id",
                "sentinel.tasks.engagement_id",
                "sentinel.tasks.id",
            ],
            name="fk_job_outbox_task",
        ),
        Index(
            "ix_sentinel_job_outbox_pending",
            "id",
            postgresql_where="dispatched_at IS NULL",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger(), Identity(always=True), primary_key=True
    )
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    run_id: Mapped[UUID] = mapped_column(Uuid())
    task_id: Mapped[UUID] = mapped_column(Uuid())
    task_version: Mapped[int] = mapped_column(Integer())
    task_type: Mapped[str] = mapped_column(String(40))
    input_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Worker(Base):
    __tablename__ = "workers"

    id: Mapped[UUID] = mapped_column(
        Uuid(), primary_key=True, server_default=func.gen_random_uuid()
    )
    name: Mapped[str] = mapped_column(String(64), unique=True)
    login: Mapped[str] = mapped_column(String(63), unique=True)
    disabled: Mapped[bool] = mapped_column(Boolean(), server_default=false())
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaskLease(Base):
    __tablename__ = "task_leases"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "task_id"],
            [
                "sentinel.tasks.org_id",
                "sentinel.tasks.engagement_id",
                "sentinel.tasks.id",
            ],
            name="fk_task_lease_task",
        ),
        UniqueConstraint("task_id", "attempt", name="uq_task_lease_attempt"),
        Index(
            "uq_task_lease_active",
            "task_id",
            unique=True,
            postgresql_where="released_at IS NULL",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True)
    task_id: Mapped[UUID] = mapped_column(Uuid())
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    worker_id: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.workers.id"))
    task_version: Mapped[int] = mapped_column(Integer())
    acquired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(20))
    attempt: Mapped[int] = mapped_column(Integer())


class TaskResult(Base):
    __tablename__ = "task_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "task_id"],
            [
                "sentinel.tasks.org_id",
                "sentinel.tasks.engagement_id",
                "sentinel.tasks.id",
            ],
            name="fk_task_result_task",
        ),
    )

    task_id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    lease_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.task_leases.id")
    )
    result: Mapped[dict[str, object]] = mapped_column(JSONB())
    result_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TaskPolicyDecision(Base):
    __tablename__ = "task_policy_decisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "task_id"],
            [
                "sentinel.tasks.org_id",
                "sentinel.tasks.engagement_id",
                "sentinel.tasks.id",
            ],
            name="fk_task_policy_task",
        ),
        Index("ix_sentinel_task_policy_decisions_task", "task_id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger(), Identity(always=True), primary_key=True
    )
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[EngagementUUID] = mapped_column(Uuid())
    task_id: Mapped[UUID] = mapped_column(Uuid())
    task_version: Mapped[int] = mapped_column(Integer())
    stage: Mapped[str] = mapped_column(String(8))
    outcome: Mapped[str] = mapped_column(String(16))
    reasons: Mapped[list[str]] = mapped_column(ARRAY(Text()), server_default="{}")
    policy_version: Mapped[str] = mapped_column(String(32))
    scope_revision: Mapped[int | None] = mapped_column(Integer())
    decided_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReportSnapshot(Base):
    """Append-only: the database refuses updates and deletes (0055)."""

    __tablename__ = "report_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        UniqueConstraint(
            "org_id", "engagement_id", "revision", name="uq_report_snapshot_revision"
        ),
        UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_report_snapshot_binding"
        ),
        Index(
            "ix_sentinel_report_snapshots_engagement",
            "org_id",
            "engagement_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    revision: Mapped[int] = mapped_column(Integer())
    schema_version: Mapped[str] = mapped_column(String(40))
    scope_revision: Mapped[int] = mapped_column(Integer())
    content: Mapped[str] = mapped_column(Text())
    content_sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReportNarrative(Base):
    """Append-only AI draft of a snapshot's narrative (0056)."""

    __tablename__ = "report_narratives"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "snapshot_id"],
            [
                "sentinel.report_snapshots.org_id",
                "sentinel.report_snapshots.engagement_id",
                "sentinel.report_snapshots.id",
            ],
        ),
        Index(
            "ix_sentinel_report_narratives_snapshot",
            "org_id",
            "snapshot_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    snapshot_id: Mapped[UUID] = mapped_column(Uuid())
    schema_version: Mapped[str] = mapped_column(String(40))
    prompt_version: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120))
    invalid_paragraphs: Mapped[int] = mapped_column(Integer())
    content: Mapped[str] = mapped_column(Text())
    content_sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReportRelease(Base):
    """Append-only reviewer release of a snapshot, or an amendment of one (0057)."""

    __tablename__ = "report_releases"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "snapshot_id"],
            [
                "sentinel.report_snapshots.org_id",
                "sentinel.report_snapshots.engagement_id",
                "sentinel.report_snapshots.id",
            ],
        ),
        UniqueConstraint("amends_release_id", name="uq_report_release_amends_once"),
        UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_report_release_binding"
        ),
        Index(
            "uq_report_release_first",
            "org_id",
            "engagement_id",
            unique=True,
            postgresql_where=text("amends_release_id IS NULL"),
        ),
        Index(
            "ix_sentinel_report_releases_engagement",
            "org_id",
            "engagement_id",
            "approved_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    snapshot_id: Mapped[UUID] = mapped_column(Uuid())
    snapshot_sha256: Mapped[str] = mapped_column(String(64))
    narrative_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.report_narratives.id")
    )
    amends_release_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.report_releases.id")
    )
    reason: Mapped[str] = mapped_column(String(2000))
    qa_passed: Mapped[bool] = mapped_column(Boolean())
    approved_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    approved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Retest(Base):
    """A retest round of a confirmed finding (0058); closed rounds are immutable."""

    __tablename__ = "retests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "finding_id"],
            [
                "sentinel.findings.org_id",
                "sentinel.findings.engagement_id",
                "sentinel.findings.id",
            ],
        ),
        UniqueConstraint("org_id", "engagement_id", "id", name="uq_retest_binding"),
        UniqueConstraint("finding_id", "round", name="uq_retest_round"),
        Index(
            "uq_retest_open",
            "finding_id",
            unique=True,
            postgresql_where=text("status = 'scheduled'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid())
    round: Mapped[int] = mapped_column(Integer())
    status: Mapped[str] = mapped_column(String(9))
    scheduled_for: Mapped[date | None] = mapped_column(Date())
    requested_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    disposition: Mapped[str | None] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(2000))
    decided_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RetestEvidence(Base):
    __tablename__ = "retest_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "retest_id"],
            [
                "sentinel.retests.org_id",
                "sentinel.retests.engagement_id",
                "sentinel.retests.id",
            ],
        ),
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        Index("ix_sentinel_retest_evidence_retest", "org_id", "retest_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    retest_id: Mapped[UUID] = mapped_column(Uuid())
    artifact_id: Mapped[UUID] = mapped_column(Uuid())
    observation_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.observations.id")
    )
    locator: Mapped[str] = mapped_column(String(256))
    relation: Mapped[str] = mapped_column(String(13))
    note: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ExportRecord(Base):
    """Ledger of draft findings sent to an external reporting tool (0059)."""

    __tablename__ = "export_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id", "release_id"],
            [
                "sentinel.report_releases.org_id",
                "sentinel.report_releases.engagement_id",
                "sentinel.report_releases.id",
            ],
        ),
        UniqueConstraint(
            "release_id", "finding_id", "project_ref", name="uq_export_record"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid())
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    release_id: Mapped[UUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid())
    project_ref: Mapped[str] = mapped_column(String(128))
    remote_id: Mapped[str | None] = mapped_column(String(128))
    state: Mapped[str] = mapped_column(String(9))
    payload_sha256: Mapped[str] = mapped_column(String(64))
    remote_sha256: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ExportClaim(Base):
    """Held while one request sends a finding to one project (0059)."""

    __tablename__ = "export_claims"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
    )

    org_id: Mapped[OrganizationUUID] = mapped_column(Uuid(), primary_key=True)
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    finding_id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True)
    project_ref: Mapped[str] = mapped_column(String(128), primary_key=True)
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LegalHold(Base):
    """An owner's hold on an engagement; while active, deletion is refused (0060)."""

    __tablename__ = "legal_holds"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        Index(
            "uq_legal_hold_active",
            "engagement_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(), primary_key=True, server_default=func.gen_random_uuid()
    )
    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    placed_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    reason: Mapped[str] = mapped_column(String(500))
    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    released_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(String(500))


class DeletionRequest(Base):
    """A lead's request to delete a closed engagement, decided by an owner (0060).

    Outlives the engagement: after the purge it holds the tombstone."""

    __tablename__ = "deletion_requests"
    __table_args__ = (
        Index(
            "uq_deletion_open",
            "engagement_id",
            unique=True,
            postgresql_where=text("decision IS NULL OR decision = 'approved'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(), primary_key=True, server_default=func.gen_random_uuid()
    )
    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    engagement_id: Mapped[UUID] = mapped_column(Uuid())
    requested_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    reason: Mapped[str] = mapped_column(String(500))
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    decision: Mapped[str | None] = mapped_column(String(9))
    decided_by: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("sentinel.users.id")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(String(500))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tombstone: Mapped[dict[str, object] | None] = mapped_column(JSONB())


class PurgedObject(Base):
    """A stored evidence object whose file the purge job must remove (0060)."""

    __tablename__ = "purged_objects"

    request_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.deletion_requests.id"), primary_key=True
    )
    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    object_key: Mapped[str] = mapped_column(String(101), primary_key=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FindingTemplate(Base):
    """Reusable wording for a finding, saved by a lead (0079). No evidence or assets."""

    __tablename__ = "finding_templates"
    __table_args__ = (
        CheckConstraint("btrim(title) <> ''", name="ck_finding_template_title"),
        CheckConstraint("btrim(summary) <> ''", name="ck_finding_template_summary"),
        CheckConstraint(
            "category ~ '^[a-z_]{3,40}$'", name="ck_finding_template_category"
        ),
        CheckConstraint(
            "cwe IS NULL OR cwe ~ '^CWE-[0-9]{1,5}$'", name="ck_finding_template_cwe"
        ),
        Index("ix_sentinel_finding_templates_org_title", "org_id", "title"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    org_id: Mapped[OrganizationUUID] = mapped_column(
        Uuid(), ForeignKey("sentinel.organizations.id")
    )
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    summary: Mapped[str] = mapped_column(String(4000))
    cwe: Mapped[str | None] = mapped_column(String(16))
    created_by: Mapped[UUID] = mapped_column(Uuid(), ForeignKey("sentinel.users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
