"""Fixes from the independent review of M1-10..M2-12.

1. Approvals are decided only by reviewers; leads of unrelated engagements could
   previously read and decide them.
2. Scope entries are parsed with a safe inet conversion, so hex-only hostnames
   such as cafe.de no longer abort classification.
3. Asset classification no longer depends on the clock; the governing window is
   stored and the effective status is computed at read time.
4. Asset identifiers must be canonical IP text (no IPv6 zone IDs).
5. Created-at timestamps cannot be supplied by the API role, and new observations,
   aliases and relationships may only attach to an artifact being imported.
"""

import importlib.util
from pathlib import Path

from alembic import op

revision = "0018_review_fixes"
down_revision = "0017_download_grants"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
REVIEWER = f"""
    EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = approvals.org_id AND membership.user_id = {ACTOR}
          AND membership.role = 'reviewer'
    )
"""

TRY_INET = """
CREATE FUNCTION sentinel.try_inet(value text) RETURNS inet
LANGUAGE plpgsql IMMUTABLE SET search_path TO pg_catalog
AS $body$
BEGIN
    IF value !~ '^[0-9A-Fa-f.:]+(/[0-9]{1,3})?$' THEN
        RETURN NULL;
    END IF;
    RETURN value::inet;
EXCEPTION WHEN others THEN
    RETURN NULL;
END
$body$
"""

STATUS = """
CREATE FUNCTION sentinel.asset_scope_status(engagement uuid, address text)
RETURNS TABLE (status text, scope_revision uuid, valid_from timestamptz, valid_until timestamptz)
LANGUAGE plpgsql STABLE SET search_path TO pg_catalog
AS $body$
DECLARE
    decided record;
    entry text;
    network inet;
    host text;
    ip inet := sentinel.try_inet(address);
    covered boolean := false;
BEGIN
    SELECT scope.id, scope.status, scope.rules, scope.starts_at, scope.expires_at
    INTO decided
    FROM sentinel.scope_revisions AS scope
    WHERE scope.engagement_id = engagement AND scope.status <> 'draft'
    ORDER BY scope.approved_at DESC, scope.revision DESC
    LIMIT 1;
    IF ip IS NULL OR decided.id IS NULL OR decided.status <> 'approved' THEN
        RETURN QUERY SELECT 'unscoped'::text, NULL::uuid, NULL::timestamptz, NULL::timestamptz;
        RETURN;
    END IF;

    FOR entry IN SELECT jsonb_array_elements_text(decided.rules -> 'exclusions') LOOP
        network := sentinel.try_inet(entry);
        IF network IS NOT NULL THEN
            IF family(network) = family(ip) AND network >>= ip THEN
                RETURN QUERY SELECT 'excluded'::text, decided.id, decided.starts_at, decided.expires_at;
                RETURN;
            END IF;
        ELSIF entry ~ '^https?://' THEN
            host := coalesce(
                substring(entry from '^https?://\\[([^]]+)\\]'),
                substring(entry from '^https?://([^/:]+)')
            );
            IF host = address THEN
                RETURN QUERY SELECT 'excluded'::text, decided.id, decided.starts_at, decided.expires_at;
                RETURN;
            END IF;
        END IF;
    END LOOP;

    FOR entry IN SELECT jsonb_array_elements_text(decided.rules -> 'targets') LOOP
        network := sentinel.try_inet(entry);
        IF network IS NOT NULL AND family(network) = family(ip) AND network >>= ip THEN
            covered := true;
        END IF;
    END LOOP;
    RETURN QUERY SELECT
        CASE WHEN covered THEN 'in_scope' ELSE 'out_of_scope' END,
        decided.id, decided.starts_at, decided.expires_at;
END
$body$
"""

CLASSIFY = """
CREATE OR REPLACE FUNCTION sentinel.classify_asset() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
DECLARE
    computed record;
    review_changed boolean := TG_OP = 'UPDATE'
        AND NEW.scope_review IS DISTINCT FROM OLD.scope_review;
BEGIN
    SELECT * INTO computed
    FROM sentinel.asset_scope_status(NEW.engagement_id, NEW.canonical_identifier);
    NEW.scope_status := computed.status;
    NEW.scope_revision_id := computed.scope_revision;
    NEW.scope_valid_from := computed.valid_from;
    NEW.scope_valid_until := computed.valid_until;

    IF NEW.scope_status = 'in_scope' THEN
        NEW.scope_review := 'not_required';
    ELSIF TG_OP = 'INSERT' OR OLD.scope_status IS DISTINCT FROM NEW.scope_status
          OR OLD.scope_revision_id IS DISTINCT FROM NEW.scope_revision_id THEN
        NEW.scope_review := 'pending';
    ELSIF review_changed THEN
        IF NOT (OLD.scope_review = 'pending' AND NEW.scope_review = 'acknowledged') THEN
            RAISE EXCEPTION 'scope review can only move from pending to acknowledged'
                USING ERRCODE = '23514';
        END IF;
    ELSE
        NEW.scope_review := OLD.scope_review;
    END IF;
    RETURN NEW;
END
$body$
"""

# Read-time view of scope: outside the governing window an asset is unscoped.
EFFECTIVE = """
CREATE FUNCTION sentinel.effective_scope_status(
    status text, valid_from timestamptz, valid_until timestamptz
) RETURNS text
LANGUAGE sql STABLE SET search_path TO pg_catalog
AS $body$
    SELECT CASE
        WHEN status = 'unscoped' THEN 'unscoped'
        WHEN valid_from IS NULL OR valid_until IS NULL THEN 'unscoped'
        WHEN now() < valid_from OR now() >= valid_until THEN 'unscoped'
        ELSE status
    END
$body$
"""

PROVENANCE_TABLES = ("observations", "asset_aliases", "relationships")
INSERT_COLUMNS = {
    "observations": "id, org_id, engagement_id, artifact_id, asset_id, source_observation_id, "
    "parser, parser_version, protocol, port, state, service, attributes, observed_at, "
    "locator, service_id",
    "asset_aliases": "id, org_id, engagement_id, asset_id, alias_type, alias, artifact_id, "
    "locator, confidence",
    "relationships": "id, org_id, engagement_id, from_asset_id, to_asset_id, relationship_type, "
    "evidence, artifact_id, confidence",
    "artifact_derivatives": "id, org_id, engagement_id, original_artifact_id, "
    "derived_artifact_id, tool, tool_version, reason, original_sha256, created_by, details",
    "assets": "id, org_id, engagement_id, asset_type, canonical_identifier, first_seen, "
    "last_seen, scope_status, scope_review, scope_revision_id",
    "services": "id, org_id, engagement_id, asset_id, protocol, port, current_observation_id",
}


def visible(table: str) -> str:
    return f"""
        org_id = {TENANT}
        AND EXISTS (
            SELECT 1 FROM sentinel.engagements AS engagement
            WHERE engagement.org_id = {table}.org_id AND engagement.id = {table}.engagement_id
        )
    """


def importing(table: str) -> str:
    return f"""
        EXISTS (
            SELECT 1 FROM sentinel.artifacts AS artifact
            WHERE artifact.id = {table}.artifact_id AND artifact.state = 'quarantined'
        )
    """


def _previous(name: str):
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade() -> None:
    # 1. Reviewer-only approval decisions and reads (besides the requester).
    op.execute("DROP POLICY read_approval ON sentinel.approvals")
    op.execute("DROP POLICY decide_approval ON sentinel.approvals")
    op.execute(f"""
        CREATE POLICY read_approval ON sentinel.approvals FOR SELECT TO sentinel_runtime
        USING (org_id = {TENANT} AND (requested_by = {ACTOR} OR {REVIEWER}))
    """)
    op.execute(f"""
        CREATE POLICY decide_approval ON sentinel.approvals FOR UPDATE TO sentinel_runtime
        USING (org_id = {TENANT} AND status = 'pending' AND requested_by <> {ACTOR} AND {REVIEWER})
        WITH CHECK (
            org_id = {TENANT} AND status IN ('granted', 'rejected') AND decided_by = {ACTOR}
        )
    """)

    # 2 and 3. Safe parsing and clock-independent classification with a stored window.
    op.execute(TRY_INET)
    op.execute("ALTER TABLE sentinel.assets ADD COLUMN scope_valid_from timestamptz")
    op.execute("ALTER TABLE sentinel.assets ADD COLUMN scope_valid_until timestamptz")
    op.execute("DROP FUNCTION sentinel.asset_scope_status(uuid, text)")
    op.execute(STATUS)
    op.execute(CLASSIFY)
    op.execute(EFFECTIVE)
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.asset_scope_status(uuid, text) TO sentinel_runtime"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.effective_scope_status"
        "(text, timestamptz, timestamptz) TO sentinel_runtime"
    )
    op.execute("GRANT EXECUTE ON FUNCTION sentinel.try_inet(text) TO sentinel_runtime")
    op.execute(
        "GRANT UPDATE (scope_valid_from, scope_valid_until) ON sentinel.assets TO sentinel_runtime"
    )

    # 4. Canonical IP text only.
    op.execute("""
        ALTER TABLE sentinel.assets ADD CONSTRAINT ck_asset_canonical_ip
        CHECK (sentinel.try_inet(canonical_identifier) IS NOT NULL
               AND host(sentinel.try_inet(canonical_identifier)) = canonical_identifier)
    """)
    op.execute("UPDATE sentinel.assets SET scope_status = scope_status")

    # 5. Column-limited inserts and import-time-only provenance.
    for table, columns in INSERT_COLUMNS.items():
        op.execute(f"REVOKE INSERT ON sentinel.{table} FROM sentinel_runtime")
        op.execute(f"GRANT INSERT ({columns}) ON sentinel.{table} TO sentinel_runtime")
    for table in PROVENANCE_TABLES:
        op.execute(f"DROP POLICY add_{table} ON sentinel.{table}")
        op.execute(f"""
            CREATE POLICY add_{table} ON sentinel.{table} FOR INSERT TO sentinel_runtime
            WITH CHECK ({visible(table)} AND {importing(table)})
        """)


def downgrade() -> None:
    for table in PROVENANCE_TABLES:
        op.execute(f"DROP POLICY add_{table} ON sentinel.{table}")
        op.execute(f"""
            CREATE POLICY add_{table} ON sentinel.{table} FOR INSERT TO sentinel_runtime
            WITH CHECK ({visible(table)})
        """)
    for table in INSERT_COLUMNS:
        op.execute(f"REVOKE INSERT ON sentinel.{table} FROM sentinel_runtime")
        op.execute(f"GRANT INSERT ON sentinel.{table} TO sentinel_runtime")
    # 0011 granted column-limited inserts on artifacts; assets/services had full inserts.
    op.execute("ALTER TABLE sentinel.assets DROP CONSTRAINT ck_asset_canonical_ip")
    op.execute(
        "DROP FUNCTION sentinel.effective_scope_status(text, timestamptz, timestamptz)"
    )
    op.execute("DROP FUNCTION sentinel.asset_scope_status(uuid, text)")
    previous = _previous("0014_asset_scope")
    op.execute(previous.STATUS)
    op.execute(
        previous.CLASSIFY.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.asset_scope_status(uuid, text) TO sentinel_runtime"
    )
    op.execute("ALTER TABLE sentinel.assets DROP COLUMN scope_valid_until")
    op.execute("ALTER TABLE sentinel.assets DROP COLUMN scope_valid_from")
    op.execute("DROP FUNCTION sentinel.try_inet(text)")
    approvals = _previous("0008_approvals")
    op.execute("DROP POLICY read_approval ON sentinel.approvals")
    op.execute("DROP POLICY decide_approval ON sentinel.approvals")
    op.execute(f"""
        CREATE POLICY read_approval ON sentinel.approvals FOR SELECT TO sentinel_runtime
        USING (org_id = {TENANT} AND (requested_by = {ACTOR} OR {approvals.DECIDER}))
    """)
    op.execute(f"""
        CREATE POLICY decide_approval ON sentinel.approvals FOR UPDATE TO sentinel_runtime
        USING (org_id = {TENANT} AND status = 'pending' AND requested_by <> {ACTOR}
               AND {approvals.DECIDER})
        WITH CHECK (
            org_id = {TENANT} AND status IN ('granted', 'rejected') AND decided_by = {ACTOR}
        )
    """)
