"""Fixes from the independent review of M5-04..M5-08.

* Policy decisions are recorded only through `sentinel.record_task_decision()`. The
  runtime role can no longer insert rows itself. For an `allow` the function re-checks,
  in SQL, a floor of the policy that the database can verify on its own:
  - the decider is a member of the task's organization, with a role the action
    permits;
  - the action is enabled, and an approval-gated action is leaving
    `awaiting_approval`;
  - no global or engagement stop is active;
  - the pinned scope revision is the one in force, and it allows the action's
    activity and confidential data;
  - every asset the input references exists in the engagement, lies inside an
    approved target and touches no exclusion.

  An application that skips or forges the Python policy check therefore still cannot
  queue a task outside the approved scope.
* `task_scope_valid` and `guard_task_queue` are no longer executable by PUBLIC.
* `finish_lease` reports failure only; a task reaches `evidence_collected` only through
  `submit_result`, together with its stored result.
* Worker calls lock the task before its lease (the same order as cancellation, which
  updates the task and then releases the lease), so the two cannot deadlock. The fenced
  version and state predicate is restored on the task update.
* Row security is forced on `task_results`.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic import op

revision = "0043_review_fixes"
down_revision = "0042_task_approvals"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
ORG = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"

# The database's copy of the enabled, executable policy rules (policy 2026-12-01.1).
# tests/test_policy_floor.py fails if it drifts from packages/domain/policy.py.
FLOOR_RULES = (
    ("parse_fixture", "{lead,analyst}", "fixture_import", False, False),
    ("import_evidence", "{lead,analyst}", "evidence_import", True, False),
    ("review_inventory", "{lead,analyst}", "local_analysis", False, False),
    ("review_configuration_evidence", "{lead,analyst}", "local_analysis", False, False),
    ("review_advisory_applicability", "{lead,analyst}", "local_analysis", False, False),
    ("review_coverage", "{lead,analyst}", "local_analysis", False, False),
    ("review_finding", "{lead,analyst,reviewer}", "local_analysis", False, False),
    ("request_analyst_evidence", "{lead,analyst}", "local_analysis", False, False),
    ("draft_report", "{lead,analyst,reviewer}", "draft_report", False, False),
    ("export_report", "{lead}", "draft_report", False, True),
)


def _rules_sql() -> str:
    rows = ",\n            ".join(
        f"('{action}', '{roles}'::text[], '{activity}', {str(targets).lower()}, "
        f"{str(approval).lower()})"
        for action, roles, activity, targets, approval in FLOOR_RULES
    )
    return f"(VALUES\n            {rows}\n        ) AS r(action, roles, activity, needs_targets, approval)"


RECORD = f"""
CREATE FUNCTION sentinel.record_task_decision(
    p_task uuid, p_task_version integer, p_stage text, p_outcome text,
    p_reasons text[], p_policy_version text, p_scope_revision integer
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    actor uuid := {ACTOR};
    org uuid := {ORG};
    task record;
    member text;
    rule record;
    rules jsonb;
    wanted text[];
    problem text;
BEGIN
    IF actor IS NULL OR org IS NULL THEN
        RAISE EXCEPTION 'tenant_context_required' USING ERRCODE = '42501';
    END IF;
    SELECT t.id, t.org_id, t.engagement_id, t.task_type, t.input, t.state, t.version
    INTO task FROM sentinel.tasks AS t WHERE t.id = p_task AND t.org_id = org;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'task_unavailable' USING ERRCODE = '42501';
    END IF;
    SELECT m.role INTO member
    FROM sentinel.memberships AS m JOIN sentinel.organizations AS o ON o.id = m.org_id
    WHERE m.org_id = org AND m.user_id = actor AND o.status = 'active';
    IF member IS NULL THEN
        RAISE EXCEPTION 'not_a_member' USING ERRCODE = '42501';
    END IF;
    IF p_task_version IS DISTINCT FROM task.version THEN
        RAISE EXCEPTION 'stale_task_version' USING ERRCODE = '40001';
    END IF;

    IF p_outcome = 'allow' THEN
        SELECT * INTO rule FROM {_rules_sql()} WHERE r.action = task.task_type::text;
        IF NOT FOUND THEN
            problem := 'action_not_executable';
        ELSIF NOT member = ANY (rule.roles) THEN
            problem := 'role_not_permitted';
        ELSIF rule.approval AND task.state <> 'awaiting_approval' THEN
            problem := 'approval_required';
        ELSIF EXISTS (SELECT 1 FROM sentinel.global_controls WHERE stopped) THEN
            problem := 'global_stop';
        ELSIF NOT EXISTS (
            SELECT 1 FROM sentinel.engagements AS e
            WHERE e.org_id = task.org_id AND e.id = task.engagement_id
              AND NOT e.stop_flag AND e.status NOT IN ('stopped', 'closed')
        ) THEN
            problem := 'engagement_stopped';
        ELSIF p_scope_revision IS NULL OR NOT sentinel.task_scope_valid(
            task.org_id, task.engagement_id, p_scope_revision
        ) THEN
            problem := 'no_authorized_scope';
        END IF;
        IF problem IS NULL THEN
            SELECT s.rules INTO rules FROM sentinel.scope_revisions AS s
            WHERE s.org_id = task.org_id AND s.engagement_id = task.engagement_id
              AND s.revision = p_scope_revision;
            IF NOT coalesce(rules -> 'allowed_activities' ? rule.activity, false) THEN
                problem := 'activity_not_allowed';
            ELSIF coalesce(rules ->> 'classification', '')
                  NOT IN ('confidential', 'restricted') THEN
                problem := 'data_classification_exceeds_scope';
            END IF;
        END IF;
        IF problem IS NULL THEN
            -- The assets the input references, as the Python policy reads them.
            wanted := ARRAY(
                SELECT v FROM (
                    SELECT task.input ->> 'asset_id' AS v
                    UNION ALL
                    SELECT jsonb_array_elements_text(
                        CASE WHEN jsonb_typeof(task.input -> 'asset_ids') = 'array'
                             THEN task.input -> 'asset_ids' ELSE '[]'::jsonb END
                    )
                ) AS ids WHERE v IS NOT NULL AND v <> ''
            );
            IF rule.needs_targets AND cardinality(wanted) = 0 THEN
                problem := 'targets_required';
            ELSIF EXISTS (
                SELECT 1 FROM unnest(wanted) AS w(v)
                WHERE NOT pg_input_is_valid(w.v, 'uuid')
                   OR NOT EXISTS (
                       SELECT 1 FROM sentinel.assets AS a
                       WHERE a.id = w.v::uuid AND a.org_id = task.org_id
                         AND a.engagement_id = task.engagement_id
                   )
            ) THEN
                problem := 'unknown_asset';
            ELSIF EXISTS (
                SELECT 1 FROM sentinel.assets AS a
                WHERE a.id IN (SELECT w.v::uuid FROM unnest(wanted) AS w(v))
                  AND (
                      NOT pg_input_is_valid(a.canonical_identifier, 'inet')
                      OR NOT EXISTS (
                          SELECT 1 FROM jsonb_array_elements_text(
                              coalesce(rules -> 'targets', '[]'::jsonb)) AS t(v)
                          WHERE pg_input_is_valid(t.v, 'inet')
                            AND a.canonical_identifier::inet <<= t.v::inet
                      )
                  )
            ) THEN
                problem := 'target_out_of_scope';
            ELSIF EXISTS (
                SELECT 1 FROM sentinel.assets AS a
                CROSS JOIN LATERAL (
                    SELECT x.v, btrim(substring(
                        x.v FROM '^[^:/?#]+://(?:[^@/?#]*@)?(\\[[^]]*\\]|[^:/?#]*)'
                    ), '[]') AS host
                    FROM jsonb_array_elements_text(
                        coalesce(rules -> 'exclusions', '[]'::jsonb)) AS x(v)
                ) AS e
                WHERE a.id IN (SELECT w.v::uuid FROM unnest(wanted) AS w(v))
                  AND (
                      (pg_input_is_valid(e.v, 'inet')
                       AND a.canonical_identifier::inet && e.v::inet)
                      OR (pg_input_is_valid(e.host, 'inet')
                          AND a.canonical_identifier::inet = e.host::inet)
                  )
            ) THEN
                problem := 'target_excluded';
            END IF;
        END IF;
        IF problem IS NOT NULL THEN
            RAISE EXCEPTION 'policy_floor:%', problem USING ERRCODE = '23514';
        END IF;
    END IF;

    INSERT INTO sentinel.task_policy_decisions
        (org_id, engagement_id, task_id, task_version, stage, outcome, reasons,
         policy_version, scope_revision, decided_by)
    VALUES
        (task.org_id, task.engagement_id, task.id, p_task_version, p_stage, p_outcome,
         coalesce(p_reasons, '{{}}'), p_policy_version,
         CASE WHEN p_outcome = 'allow' THEN p_scope_revision END, actor);
END
$body$
"""

SIGNATURE = (
    "sentinel.record_task_decision(uuid, integer, text, text, text[], text, integer)"
)

# Worker calls: lock the task row first, then the lease (cancellation's order).
LOCK_TASK_FIRST = """
    PERFORM 1 FROM sentinel.tasks AS t
    WHERE t.id = (
        SELECT l.task_id FROM sentinel.task_leases AS l
        WHERE l.id = p_lease AND l.worker_id = worker
    )
    FOR UPDATE;
    SELECT l.id, l.task_id, l.org_id, l.engagement_id, l.task_version INTO lease"""
LEASE_SELECT = (
    "\n    SELECT l.id, l.task_id, l.org_id, l.engagement_id, l.task_version INTO lease"
)
FINISH_OUTCOMES = "IF p_outcome NOT IN ('evidence_collected', 'failed_retryable', 'failed_final') THEN"
FINISH_UPDATE = """    SET state = p_outcome, state_reason = p_reason, version = lease.task_version + 1
    WHERE id = lease.task_id;
END"""
FENCED_FINISH_UPDATE = """    SET state = p_outcome, state_reason = p_reason, version = lease.task_version + 1
    WHERE id = lease.task_id AND version = lease.task_version AND state = 'running';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
END"""
SUBMIT_UPDATE = """        version = lease.task_version + 1
    WHERE id = lease.task_id;
    INSERT INTO sentinel.task_results"""
FENCED_SUBMIT_UPDATE = """        version = lease.task_version + 1
    WHERE id = lease.task_id AND version = lease.task_version AND state = 'running';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
    INSERT INTO sentinel.task_results"""


def _earlier(name: str) -> ModuleType:
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_sentinel_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def live_functions() -> str:
    """0041's lease functions with this migration's changes."""
    policy = _earlier("0041_task_policy")
    functions: str = policy._live_functions(policy.SCOPE_HALT)
    replacements = (
        (LEASE_SELECT, "\n" + LOCK_TASK_FIRST.lstrip("\n"), 4),
        (
            FINISH_OUTCOMES,
            "IF p_outcome NOT IN ('failed_retryable', 'failed_final') THEN",
            1,
        ),
        (FINISH_UPDATE, FENCED_FINISH_UPDATE, 1),
        (SUBMIT_UPDATE, FENCED_SUBMIT_UPDATE, 1),
    )
    for old, new, count in replacements:
        assert functions.count(old) == count, old
        functions = functions.replace(old, new)
    return functions


OWNER_READS = ("memberships", "organizations", "assets", "scope_revisions", "approvals")


def upgrade() -> None:
    op.execute(
        "REVOKE ALL ON FUNCTION sentinel.task_scope_valid(uuid, uuid, integer) "
        "FROM PUBLIC"
    )
    op.execute("REVOKE ALL ON FUNCTION sentinel.guard_task_queue() FROM PUBLIC")

    op.execute(
        "DROP POLICY add_task_policy_decisions ON sentinel.task_policy_decisions"
    )
    op.execute("REVOKE INSERT ON sentinel.task_policy_decisions FROM sentinel_runtime")
    # The definer functions run as the owner; these tables force row security.
    op.execute(
        "CREATE POLICY record_task_decisions ON sentinel.task_policy_decisions "
        "FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true)"
    )
    for table in OWNER_READS:
        op.execute(
            f"CREATE POLICY policy_floor_{table} ON sentinel.{table} "
            "FOR SELECT TO CURRENT_USER USING (true)"
        )
    op.execute(RECORD)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO sentinel_runtime")

    op.execute(live_functions())

    op.execute(
        "CREATE POLICY lease_functions_task_results ON sentinel.task_results "
        "FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true)"
    )
    op.execute("ALTER TABLE sentinel.task_results FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("ALTER TABLE sentinel.task_results NO FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY lease_functions_task_results ON sentinel.task_results")
    policy = _earlier("0041_task_policy")
    op.execute(policy._live_functions(policy.SCOPE_HALT))
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    for table in OWNER_READS:
        op.execute(f"DROP POLICY policy_floor_{table} ON sentinel.{table}")
    op.execute("DROP POLICY record_task_decisions ON sentinel.task_policy_decisions")
    op.execute(
        "GRANT INSERT (org_id, engagement_id, task_id, task_version, stage, outcome, "
        "reasons, policy_version, scope_revision, decided_by) "
        "ON sentinel.task_policy_decisions TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY add_task_policy_decisions ON sentinel.task_policy_decisions
        FOR INSERT TO sentinel_runtime
        WITH CHECK (org_id = {ORG} AND decided_by = {ACTOR})
    """)
    op.execute("GRANT EXECUTE ON FUNCTION sentinel.guard_task_queue() TO PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.task_scope_valid(uuid, uuid, integer) "
        "TO PUBLIC"
    )
