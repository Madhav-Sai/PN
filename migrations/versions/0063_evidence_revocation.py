"""Revoke evidence (H-09).

The engagement's lead can revoke an artifact (a wrong upload, a client withdrawing
consent): its state becomes `revoked`, with who, when and why. The original bytes
stay stored and immutable (retention decides when they go); redacted copies derived
from it are revoked with it. From then on:

* no new finding evidence, check evidence or retest evidence may cite it
  (statement-independent row triggers, so no code path can forget);
* the application flags findings that cite it, release QA blocks any snapshot that
  cites it and export preview marks those findings not exportable;
* snapshots already taken are immutable and stay exactly as they were.

Revocation is final: a revoked artifact never becomes usable again (upload it anew).
"""

from alembic import op

revision = "0063_evidence_revocation"
down_revision = "0062_approval_expiry"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"

GUARD = """
CREATE OR REPLACE FUNCTION sentinel.protect_artifact() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'artifacts are removed only by retention jobs' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.sha256, NEW.size_bytes, NEW.media_type,
           NEW.object_key, NEW.classification, NEW.source, NEW.display_name,
           NEW.received_at, NEW.created_by)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.sha256, OLD.size_bytes, OLD.media_type,
           OLD.object_key, OLD.classification, OLD.source, OLD.display_name,
           OLD.received_at, OLD.created_by)
    THEN
        RAISE EXCEPTION 'artifact metadata is immutable' USING ERRCODE = '23514';
    END IF;
    IF OLD.state = 'quarantined' AND NEW.state IN ('accepted', 'rejected')
       AND NEW.revoked_at IS NULL THEN
        RETURN NEW;
    END IF;
    IF OLD.state IN ('quarantined', 'accepted') AND NEW.state = 'revoked'
       AND NEW.revoked_by IS NOT NULL AND NEW.revoked_at IS NOT NULL THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'invalid artifact state transition' USING ERRCODE = '23514';
END $$;
"""

REFUSE = """
CREATE FUNCTION sentinel.refuse_revoked_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM sentinel.artifacts
               WHERE id = NEW.artifact_id AND state = 'revoked') THEN
        RAISE EXCEPTION 'evidence_revoked' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
"""

REVOKE = f"""
CREATE FUNCTION sentinel.revoke_artifact(p_artifact uuid, p_reason text)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
DECLARE
    target record;
    revoked integer;
BEGIN
    SELECT a.id, a.state, a.engagement_id INTO target
    FROM sentinel.artifacts AS a
    JOIN sentinel.engagements AS e ON e.id = a.engagement_id AND e.org_id = a.org_id
    JOIN sentinel.memberships AS m ON m.org_id = e.org_id AND m.user_id = e.lead_id
    WHERE a.id = p_artifact AND a.org_id = {TENANT}
      AND e.lead_id = {ACTOR} AND m.role = 'lead'
    FOR UPDATE OF a;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'artifact_unavailable' USING ERRCODE = 'P0002';
    END IF;
    IF target.state = 'revoked' THEN
        RAISE EXCEPTION 'artifact_already_revoked' USING ERRCODE = '55000';
    END IF;
    IF target.state = 'rejected' THEN
        RAISE EXCEPTION 'artifact_rejected' USING ERRCODE = '55000';
    END IF;
    IF p_reason IS NULL OR length(btrim(p_reason)) = 0 OR length(p_reason) > 500 THEN
        RAISE EXCEPTION 'reason_required' USING ERRCODE = '22023';
    END IF;
    -- The original and every copy derived from it (redactions) go together.
    UPDATE sentinel.artifacts
    SET state = 'revoked', state_reason = p_reason,
        revoked_by = {ACTOR}, revoked_at = now()
    WHERE org_id = {TENANT} AND state IN ('quarantined', 'accepted')
      AND (id = p_artifact OR id IN (
          SELECT derived_artifact_id FROM sentinel.artifact_derivatives
          WHERE original_artifact_id = p_artifact));
    GET DIAGNOSTICS revoked = ROW_COUNT;
    RETURN revoked;
END $$;
"""

EVIDENCE_TABLES = ("evidence_links", "check_evidence", "retest_evidence")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sentinel.artifacts ADD COLUMN revoked_by uuid "
        "REFERENCES sentinel.users (id)"
    )
    op.execute("ALTER TABLE sentinel.artifacts ADD COLUMN revoked_at timestamptz")
    op.execute("ALTER TABLE sentinel.artifacts DROP CONSTRAINT ck_artifact_state")
    op.execute(
        "ALTER TABLE sentinel.artifacts ADD CONSTRAINT ck_artifact_state CHECK "
        "(state IN ('quarantined', 'accepted', 'rejected', 'revoked'))"
    )
    op.execute(
        "ALTER TABLE sentinel.artifacts DROP CONSTRAINT ck_artifact_state_reason"
    )
    op.execute(
        "ALTER TABLE sentinel.artifacts ADD CONSTRAINT ck_artifact_state_reason CHECK "
        "((state IN ('rejected', 'revoked')) = (state_reason IS NOT NULL))"
    )
    op.execute(
        "ALTER TABLE sentinel.artifacts ADD CONSTRAINT ck_artifact_revoked CHECK "
        "((state = 'revoked') = (revoked_at IS NOT NULL) "
        "AND (revoked_at IS NULL) = (revoked_by IS NULL))"
    )
    op.execute(GUARD)
    op.execute(REFUSE)
    op.execute(REVOKE)
    for table in EVIDENCE_TABLES:
        op.execute(f"""
            CREATE TRIGGER {table}_not_revoked BEFORE INSERT ON sentinel.{table}
            FOR EACH ROW EXECUTE FUNCTION sentinel.refuse_revoked_evidence()
        """)
    for name, args in (
        ("refuse_revoked_evidence", ""),
        ("revoke_artifact", "uuid, text"),
    ):
        op.execute(f"REVOKE ALL ON FUNCTION sentinel.{name}({args}) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.revoke_artifact(uuid, text) "
        "TO sentinel_runtime"
    )
    # The definer functions run as the owner, which forced row security also binds.
    op.execute(
        "CREATE POLICY revocation_owner_artifacts ON sentinel.artifacts "
        "FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true)"
    )
    op.execute(
        "CREATE POLICY revocation_owner_derivatives ON sentinel.artifact_derivatives "
        "FOR SELECT TO CURRENT_USER USING (true)"
    )


def downgrade() -> None:
    # Revoked evidence must stay unusable without the revoked state: it becomes
    # rejected, keeping the reason. (Rejected artifacts are never imported again.)
    op.execute("ALTER TABLE sentinel.artifacts DROP CONSTRAINT ck_artifact_revoked")
    op.execute("ALTER TABLE sentinel.artifacts DISABLE TRIGGER artifact_guard")
    op.execute(
        "UPDATE sentinel.artifacts SET state = 'rejected', "
        "state_reason = left('revoked: ' || state_reason, 500) "
        "WHERE state = 'revoked'"
    )
    op.execute("ALTER TABLE sentinel.artifacts ENABLE TRIGGER artifact_guard")
    for table in EVIDENCE_TABLES:
        op.execute(f"DROP TRIGGER {table}_not_revoked ON sentinel.{table}")
    op.execute(
        "DROP POLICY revocation_owner_derivatives ON sentinel.artifact_derivatives"
    )
    op.execute("DROP POLICY revocation_owner_artifacts ON sentinel.artifacts")
    op.execute("DROP FUNCTION sentinel.revoke_artifact(uuid, text)")
    op.execute("DROP FUNCTION sentinel.refuse_revoked_evidence()")
    op.execute(
        GUARD.replace(
            """    IF OLD.state = 'quarantined' AND NEW.state IN ('accepted', 'rejected')
       AND NEW.revoked_at IS NULL THEN""",
            """    IF OLD.state = 'quarantined' AND NEW.state IN ('accepted', 'rejected') THEN""",
        ).replace(
            """    IF OLD.state IN ('quarantined', 'accepted') AND NEW.state = 'revoked'
       AND NEW.revoked_by IS NOT NULL AND NEW.revoked_at IS NOT NULL THEN
        RETURN NEW;
    END IF;
""",
            "",
        )
    )
    op.execute(
        "ALTER TABLE sentinel.artifacts DROP CONSTRAINT ck_artifact_state_reason"
    )
    op.execute(
        "ALTER TABLE sentinel.artifacts ADD CONSTRAINT ck_artifact_state_reason CHECK "
        "((state = 'rejected') = (state_reason IS NOT NULL))"
    )
    op.execute("ALTER TABLE sentinel.artifacts DROP CONSTRAINT ck_artifact_state")
    op.execute(
        "ALTER TABLE sentinel.artifacts ADD CONSTRAINT ck_artifact_state CHECK "
        "(state IN ('quarantined', 'accepted', 'rejected'))"
    )
    op.execute("ALTER TABLE sentinel.artifacts DROP COLUMN revoked_at")
    op.execute("ALTER TABLE sentinel.artifacts DROP COLUMN revoked_by")
