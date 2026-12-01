"""Add short-lived login attempts and opaque authentication sessions."""

import sqlalchemy as sa
from alembic import op

revision = "0003_auth_sessions"
down_revision = "0002_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_attempts",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("state_hash", sa.String(64), nullable=False),
        sa.Column("nonce", sa.String(64), nullable=False),
        sa.Column("verifier", sa.String(128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_login_attempts_expires_at",
        "login_attempts",
        ["expires_at"],
        schema="sentinel",
    )
    op.create_table(
        "auth_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("csrf_hash", sa.String(64), nullable=False),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        schema="sentinel",
    )
    for column in ("expires_at", "user_id"):
        op.create_index(
            f"ix_sentinel_auth_sessions_{column}",
            "auth_sessions",
            [column],
            schema="sentinel",
        )


def downgrade() -> None:
    op.drop_table("auth_sessions", schema="sentinel")
    op.drop_table("login_attempts", schema="sentinel")
