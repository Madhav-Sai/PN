"""Classify every asset against the engagement's current approved scope, in the database.

The trigger computes scope_status from the approved scope revision whenever an asset
is written; any value a caller supplies is overwritten, so no caller can move an
asset into scope. Out-of-scope assets stay quarantined pending analyst review.
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_asset_scope"
down_revision = "0013_services"
branch_labels = None
depends_on = None

STATUS = """
CREATE FUNCTION sentinel.asset_scope_status(engagement uuid, address text)
RETURNS TABLE (status text, scope_revision uuid)
LANGUAGE plpgsql STABLE SET search_path TO pg_catalog
AS $body$
DECLARE
    decided record;
    entry text;
    host text;
    ip inet := address::inet;
    covered boolean := false;
BEGIN
    -- The newest decided revision governs; a revoked or out-of-window one gives no scope.
    SELECT scope.id, scope.status, scope.rules, scope.starts_at, scope.expires_at
    INTO decided
    FROM sentinel.scope_revisions AS scope
    WHERE scope.engagement_id = engagement AND scope.status <> 'draft'
    ORDER BY scope.approved_at DESC, scope.revision DESC
    LIMIT 1;
    IF decided.id IS NULL OR decided.status <> 'approved'
       OR now() < decided.starts_at OR now() >= decided.expires_at THEN
        RETURN QUERY SELECT 'unscoped'::text, NULL::uuid;
        RETURN;
    END IF;

    FOR entry IN SELECT jsonb_array_elements_text(decided.rules -> 'exclusions') LOOP
        IF entry ~ '^[0-9a-f.:]+(/[0-9]+)?$' THEN
            IF family(entry::inet) = family(ip) AND entry::inet >>= ip THEN
                RETURN QUERY SELECT 'excluded'::text, decided.id;
                RETURN;
            END IF;
        ELSIF entry ~ '^https?://' THEN
            -- Excluding any URL on a host excludes that whole host as an asset.
            host := coalesce(
                substring(entry from '^https?://\\[([^]]+)\\]'),
                substring(entry from '^https?://([^/:]+)')
            );
            IF host = address THEN
                RETURN QUERY SELECT 'excluded'::text, decided.id;
                RETURN;
            END IF;
        END IF;
    END LOOP;

    FOR entry IN SELECT jsonb_array_elements_text(decided.rules -> 'targets') LOOP
        -- Only address and network entries cover a whole IP asset; hostnames and
        -- URLs never imply it (no resolution, no scope expansion).
        IF entry ~ '^[0-9a-f.:]+(/[0-9]+)?$'
           AND family(entry::inet) = family(ip) AND entry::inet >>= ip THEN
            covered := true;
        END IF;
    END LOOP;
    RETURN QUERY SELECT CASE WHEN covered THEN 'in_scope' ELSE 'out_of_scope' END, decided.id;
END
$body$
"""

CLASSIFY = """
CREATE FUNCTION sentinel.classify_asset() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
DECLARE
    computed record;
    review_changed boolean := TG_OP = 'UPDATE'
        AND NEW.scope_review IS DISTINCT FROM OLD.scope_review;
BEGIN
    SELECT * INTO computed FROM sentinel.asset_scope_status(NEW.engagement_id, NEW.canonical_identifier);
    NEW.scope_status := computed.status;
    NEW.scope_revision_id := computed.scope_revision;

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


def upgrade() -> None:
    op.add_column(
        "assets",
        sa.Column(
            "scope_status", sa.String(12), nullable=False, server_default="unscoped"
        ),
        schema="sentinel",
    )
    op.add_column(
        "assets",
        sa.Column(
            "scope_review", sa.String(12), nullable=False, server_default="pending"
        ),
        schema="sentinel",
    )
    op.add_column(
        "assets",
        sa.Column(
            "scope_revision_id", sa.Uuid(), sa.ForeignKey("sentinel.scope_revisions.id")
        ),
        schema="sentinel",
    )
    op.create_check_constraint(
        "ck_asset_scope_status",
        "assets",
        "scope_status IN ('in_scope', 'out_of_scope', 'excluded', 'unscoped')",
        schema="sentinel",
    )
    op.create_check_constraint(
        "ck_asset_scope_review",
        "assets",
        "(scope_status = 'in_scope') = (scope_review = 'not_required') "
        "AND scope_review IN ('not_required', 'pending', 'acknowledged')",
        schema="sentinel",
    )
    op.execute(STATUS)
    op.execute(CLASSIFY)
    op.execute("""
        CREATE TRIGGER asset_scope BEFORE INSERT OR UPDATE ON sentinel.assets
        FOR EACH ROW EXECUTE FUNCTION sentinel.classify_asset()
    """)
    op.execute(
        "GRANT UPDATE (scope_status, scope_review, scope_revision_id) "
        "ON sentinel.assets TO sentinel_runtime"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.asset_scope_status(uuid, text) TO sentinel_runtime"
    )
    op.execute("UPDATE sentinel.assets SET scope_status = scope_status")


def downgrade() -> None:
    op.execute("DROP TRIGGER asset_scope ON sentinel.assets")
    op.execute("DROP FUNCTION sentinel.classify_asset()")
    op.execute("DROP FUNCTION sentinel.asset_scope_status(uuid, text)")
    op.execute(
        "REVOKE UPDATE (scope_status, scope_review, scope_revision_id) "
        "ON sentinel.assets FROM sentinel_runtime"
    )
    for name in ("ck_asset_scope_review", "ck_asset_scope_status"):
        op.drop_constraint(name, "assets", schema="sentinel", type_="check")
    for column in ("scope_revision_id", "scope_review", "scope_status"):
        op.drop_column("assets", column, schema="sentinel")
