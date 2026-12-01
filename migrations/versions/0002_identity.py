"""Create organizations, users, and memberships."""

import sqlalchemy as sa
from alembic import op

revision = "0002_identity"
down_revision = "0001_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(8), nullable=False, server_default="active"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_organization_name_present"),
        sa.CheckConstraint(
            "status IN ('active', 'disabled')", name="ck_organization_status"
        ),
        schema="sentinel",
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("oidc_issuer", sa.String(512), nullable=False),
        sa.Column("oidc_subject", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(8), nullable=False, server_default="active"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "oidc_issuer", "oidc_subject", name="uq_user_oidc_identity"
        ),
        sa.CheckConstraint(
            "btrim(oidc_issuer) <> ''", name="ck_user_oidc_issuer_present"
        ),
        sa.CheckConstraint(
            "char_length(oidc_subject) > 0 AND octet_length(oidc_subject) = char_length(oidc_subject)",
            name="ck_user_oidc_subject_ascii",
        ),
        sa.CheckConstraint(
            "btrim(display_name) <> ''", name="ck_user_display_name_present"
        ),
        sa.CheckConstraint("status IN ('active', 'disabled')", name="ck_user_status"),
        schema="sentinel",
    )
    op.create_table(
        "memberships",
        sa.Column(
            "org_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.organizations.id"),
            primary_key=True,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), primary_key=True
        ),
        sa.Column("role", sa.String(8), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "role IN ('owner', 'lead', 'analyst', 'reviewer', 'client')",
            name="ck_membership_role",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_memberships_user_id", "memberships", ["user_id"], schema="sentinel"
    )


def downgrade() -> None:
    op.drop_table("memberships", schema="sentinel")
    op.drop_table("users", schema="sentinel")
    op.drop_table("organizations", schema="sentinel")
