"""Persistence models for organizations and human identities."""

from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    MetaData,
    String,
    UniqueConstraint,
    Uuid,
    false,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from packages.domain.identity import (
    AssessmentType,
    EngagementStatus,
    EngagementUUID,
    MembershipRole,
    OrganizationStatus,
    OrganizationUUID,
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
