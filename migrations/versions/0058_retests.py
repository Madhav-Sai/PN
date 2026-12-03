"""Retest lifecycle (M6-17).

A retest is a round on a confirmed finding: the lead schedules it and links the new
evidence, and an organization reviewer closes it with a disposition and a reason.
The finding row and its revision history are never changed by a retest; its current
remediation state is the latest closed round. Closed rounds and their evidence are
immutable, so the history of every retest is preserved too.

Retest evidence must be new: from an artifact received after the round was
scheduled. Dispositions that claim something about the target (fixed, partially fixed, still
open) need at least one new evidence link; accepted risk and unable to verify need
only the reason.
"""

import sqlalchemy as sa
from alembic import op

revision = "0058_retests"
down_revision = "0057_report_releases"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
DISPOSITIONS = (
    "fixed",
    "partially_fixed",
    "still_open",
    "accepted_risk",
    "unable_to_verify",
)
NEEDS_EVIDENCE = ("fixed", "partially_fixed", "still_open")
RELATIONS = ("shows_fixed", "shows_present", "context")


def visible(table: str) -> str:
    return f"""
        org_id = {TENANT}
        AND EXISTS (
            SELECT 1 FROM sentinel.engagements AS engagement
            WHERE engagement.org_id = {table}.org_id
              AND engagement.id = {table}.engagement_id
        )
    """


REVIEWER = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
          AND membership.role = 'reviewer'
    )
"""

RULES = f"""
CREATE FUNCTION sentinel.check_retest() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NOT EXISTS (
            SELECT 1 FROM sentinel.findings AS f
            WHERE f.org_id = NEW.org_id AND f.engagement_id = NEW.engagement_id
              AND f.id = NEW.finding_id AND f.status = 'confirmed'
        ) THEN
            RAISE EXCEPTION 'only a confirmed finding is retested' USING ERRCODE = '23514';
        END IF;
        IF NEW.status <> 'scheduled' OR NEW.disposition IS NOT NULL
           OR NEW.decided_by IS NOT NULL THEN
            RAISE EXCEPTION 'a retest starts scheduled' USING ERRCODE = '23514';
        END IF;
        NEW.round := COALESCE((
            SELECT max(r.round) FROM sentinel.retests AS r
            WHERE r.finding_id = NEW.finding_id), 0) + 1;
        RETURN NEW;
    END IF;
    IF OLD.status <> 'scheduled' THEN
        RAISE EXCEPTION 'a closed retest is immutable' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.finding_id, NEW.round,
           NEW.scheduled_for, NEW.requested_by, NEW.requested_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.finding_id,
           OLD.round, OLD.scheduled_for, OLD.requested_by, OLD.requested_at)
       OR NEW.status <> 'completed' THEN
        RAISE EXCEPTION 'a retest only closes' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM sentinel.memberships AS m
        WHERE m.org_id = NEW.org_id AND m.user_id = NEW.decided_by
          AND m.role = 'reviewer'
    ) OR NEW.decided_by = NEW.requested_by THEN
        RAISE EXCEPTION 'an independent reviewer closes a retest' USING ERRCODE = '23514';
    END IF;
    IF NEW.disposition IN ({", ".join(f"'{d}'" for d in NEEDS_EVIDENCE)}) AND NOT EXISTS (
        SELECT 1 FROM sentinel.retest_evidence AS e WHERE e.retest_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'this disposition needs new evidence' USING ERRCODE = '23514';
    END IF;
    NEW.decided_at := now();
    RETURN NEW;
END
$body$
"""

EVIDENCE_RULES = """
CREATE FUNCTION sentinel.check_retest_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'retest evidence is immutable' USING ERRCODE = '23514';
    END IF;
    -- Lock the round: a close in progress finishes first, then this sees it closed.
    PERFORM 1 FROM sentinel.retests AS r WHERE r.id = NEW.retest_id FOR UPDATE;
    IF NOT EXISTS (
        SELECT 1 FROM sentinel.retests AS r
        WHERE r.id = NEW.retest_id AND r.status = 'scheduled'
    ) THEN
        RAISE EXCEPTION 'evidence is added only to a scheduled retest'
            USING ERRCODE = '23514';
    END IF;
    -- Retest evidence is new: an artifact received after the round was scheduled,
    -- not the evidence the finding was confirmed on.
    IF NOT EXISTS (
        SELECT 1 FROM sentinel.artifacts AS a
        JOIN sentinel.retests AS r ON r.id = NEW.retest_id
        WHERE a.id = NEW.artifact_id AND a.received_at >= r.requested_at
    ) THEN
        RAISE EXCEPTION 'retest evidence must be received after the retest was scheduled'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.observation_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM sentinel.observations AS o
        WHERE o.id = NEW.observation_id AND o.artifact_id = NEW.artifact_id
    ) THEN
        RAISE EXCEPTION 'the observation must come from the cited artifact'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""

NO_DELETE = """
CREATE FUNCTION sentinel.protect_retest_rows() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'retest records are never deleted' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "retests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(9), nullable=False),
        sa.Column("scheduled_for", sa.Date()),
        sa.Column(
            "requested_by",
            sa.Uuid(),
            sa.ForeignKey("sentinel.users.id"),
            nullable=False,
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("disposition", sa.String(16)),
        sa.Column("reason", sa.String(2000)),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "finding_id"],
            [
                "sentinel.findings.org_id",
                "sentinel.findings.engagement_id",
                "sentinel.findings.id",
            ],
        ),
        sa.UniqueConstraint("org_id", "engagement_id", "id", name="uq_retest_binding"),
        sa.UniqueConstraint("finding_id", "round", name="uq_retest_round"),
        sa.CheckConstraint(
            "status IN ('scheduled', 'completed')", name="ck_retest_status"
        ),
        sa.CheckConstraint(
            "(status = 'scheduled' AND disposition IS NULL AND reason IS NULL "
            "AND decided_by IS NULL AND decided_at IS NULL) OR (status = 'completed' "
            "AND disposition IN ("
            + ", ".join(f"'{d}'" for d in DISPOSITIONS)
            + ") AND length(btrim(reason)) >= 10 AND decided_by IS NOT NULL "
            "AND decided_at IS NOT NULL)",
            name="ck_retest_decision",
        ),
        schema="sentinel",
    )
    # At most one open round per finding.
    op.create_index(
        "uq_retest_open",
        "retests",
        ["finding_id"],
        unique=True,
        postgresql_where=sa.text("status = 'scheduled'"),
        schema="sentinel",
    )
    op.create_table(
        "retest_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("retest_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column(
            "observation_id", sa.Uuid(), sa.ForeignKey("sentinel.observations.id")
        ),
        sa.Column("locator", sa.String(256), nullable=False),
        sa.Column("relation", sa.String(13), nullable=False),
        sa.Column("note", sa.String(1000)),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "retest_id"],
            [
                "sentinel.retests.org_id",
                "sentinel.retests.engagement_id",
                "sentinel.retests.id",
            ],
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        sa.CheckConstraint(
            "relation IN (" + ", ".join(f"'{r}'" for r in RELATIONS) + ")",
            name="ck_retest_evidence_relation",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_retest_evidence_retest",
        "retest_evidence",
        ["org_id", "retest_id"],
        schema="sentinel",
    )
    op.execute(RULES)
    op.execute(EVIDENCE_RULES)
    op.execute(NO_DELETE)
    for name in ("check_retest", "check_retest_evidence", "protect_retest_rows"):
        op.execute(f"REVOKE ALL ON FUNCTION sentinel.{name}() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER retest_rules BEFORE INSERT OR UPDATE ON sentinel.retests
        FOR EACH ROW EXECUTE FUNCTION sentinel.check_retest()
    """)
    op.execute("""
        CREATE TRIGGER retest_evidence_rules BEFORE INSERT OR UPDATE
        ON sentinel.retest_evidence
        FOR EACH ROW EXECUTE FUNCTION sentinel.check_retest_evidence()
    """)
    for table in ("retests", "retest_evidence"):
        op.execute(f"""
            CREATE TRIGGER {table}_no_delete BEFORE DELETE OR TRUNCATE ON sentinel.{table}
            FOR EACH STATEMENT EXECUTE FUNCTION sentinel.protect_retest_rows()
        """)
    # The definer functions read what they check, as the owner.
    for table in (
        "findings",
        "memberships",
        "retests",
        "retest_evidence",
        "observations",
        "artifacts",
    ):
        op.execute(
            f"CREATE POLICY retest_check_{table} ON sentinel.{table} "
            "FOR SELECT TO CURRENT_USER USING (true)"
        )
    # Under FORCE row security, the definer's SELECT ... FOR UPDATE on a round also
    # needs an UPDATE policy for the owner, or it silently locks nothing.
    op.execute(
        "CREATE POLICY retest_lock_retests ON sentinel.retests "
        "FOR UPDATE TO CURRENT_USER USING (true)"
    )
    for table in ("retests", "retest_evidence"):
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON sentinel.{table} TO sentinel_runtime")
        op.execute(f"""
            CREATE POLICY read_{table} ON sentinel.{table} FOR SELECT TO sentinel_runtime
            USING ({visible(table)})
        """)
        op.execute(f"""
            CREATE POLICY review_{table} ON sentinel.{table} FOR SELECT TO sentinel_runtime
            USING ({REVIEWER})
        """)
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, finding_id, round, status, scheduled_for,
                      requested_by)
        ON sentinel.retests TO sentinel_runtime
    """)
    op.execute(
        "GRANT UPDATE (status, disposition, reason, decided_by, decided_at) "
        "ON sentinel.retests TO sentinel_runtime"
    )
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, retest_id, artifact_id, observation_id,
                      locator, relation, note, created_by)
        ON sentinel.retest_evidence TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY schedule_retests ON sentinel.retests FOR INSERT TO sentinel_runtime
        WITH CHECK ({visible("retests")} AND requested_by = {ACTOR})
    """)
    op.execute(f"""
        CREATE POLICY close_retests ON sentinel.retests FOR UPDATE TO sentinel_runtime
        USING ({REVIEWER}) WITH CHECK ({REVIEWER} AND decided_by = {ACTOR})
    """)
    op.execute(f"""
        CREATE POLICY add_retest_evidence ON sentinel.retest_evidence
        FOR INSERT TO sentinel_runtime
        WITH CHECK ({visible("retest_evidence")} AND created_by = {ACTOR})
    """)


def downgrade() -> None:
    op.drop_table("retest_evidence", schema="sentinel")
    op.drop_table("retests", schema="sentinel")
    for table in ("findings", "memberships", "observations", "artifacts"):
        op.execute(f"DROP POLICY retest_check_{table} ON sentinel.{table}")
    for name in ("check_retest", "check_retest_evidence", "protect_retest_rows"):
        op.execute(f"DROP FUNCTION sentinel.{name}()")
