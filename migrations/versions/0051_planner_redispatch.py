"""Re-review fix: every planner role may re-dispatch, matching who may resume a run.

`resume_run` admits the planner roles (packages/database/planner.PLANNERS: lead and
analyst) and then re-dispatches the run's queued intents; 0050 allowed only leads,
so an analyst's resume aborted. The organization must also be active.
"""

from alembic import op

revision = "0051_planner_redispatch"
down_revision = "0050_review4_fixes"
branch_labels = None
depends_on = None

REDISPATCH_SQL = """
    UPDATE sentinel.job_outbox AS o
    SET dispatched_at = NULL
    FROM sentinel.tasks AS t
    WHERE o.task_id = t.id AND o.task_version = t.version
      AND t.state = 'queued' AND o.dispatched_at IS NOT NULL
"""

REDISPATCH = f"""
CREATE OR REPLACE FUNCTION sentinel.redispatch_queued(p_engagement uuid, p_run uuid)
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    org uuid := NULLIF(current_setting('sentinel.org_id', true), '')::uuid;
    actor uuid := NULLIF(current_setting('sentinel.user_id', true), '')::uuid;
    changed integer;
BEGIN
    IF org IS NULL OR actor IS NULL OR NOT EXISTS (
        SELECT 1 FROM sentinel.memberships AS m
        JOIN sentinel.organizations AS o ON o.id = m.org_id
        WHERE m.org_id = org AND m.user_id = actor AND o.status = 'active'
          AND m.role IN ('lead', 'analyst')
    ) THEN
        RAISE EXCEPTION 'permission_denied' USING ERRCODE = '42501';
    END IF;
    {REDISPATCH_SQL}
      AND t.org_id = org AND t.engagement_id = p_engagement
      AND (p_run IS NULL OR t.run_id = p_run);
    GET DIAGNOSTICS changed = ROW_COUNT;
    RETURN changed;
END
$body$
"""

PREVIOUS = f"""
CREATE OR REPLACE FUNCTION sentinel.redispatch_queued(p_engagement uuid, p_run uuid)
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    org uuid := NULLIF(current_setting('sentinel.org_id', true), '')::uuid;
    actor uuid := NULLIF(current_setting('sentinel.user_id', true), '')::uuid;
    changed integer;
BEGIN
    IF org IS NULL OR actor IS NULL OR NOT EXISTS (
        SELECT 1 FROM sentinel.memberships AS m
        WHERE m.org_id = org AND m.user_id = actor AND m.role = 'lead'
    ) THEN
        RAISE EXCEPTION 'permission_denied' USING ERRCODE = '42501';
    END IF;
    {REDISPATCH_SQL}
      AND t.org_id = org AND t.engagement_id = p_engagement
      AND (p_run IS NULL OR t.run_id = p_run);
    GET DIAGNOSTICS changed = ROW_COUNT;
    RETURN changed;
END
$body$
"""


def upgrade() -> None:
    op.execute(REDISPATCH)


def downgrade() -> None:
    op.execute(PREVIOUS)
