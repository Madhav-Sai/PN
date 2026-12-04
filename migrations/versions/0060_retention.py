"""Close engagements; retention policy, legal holds and two-person deletion (M7-09).

* A lead closes their own active or stopped engagement: terminal, and no more work.
* An organization owner sets how long closed engagements are kept
  (`organizations.retention_days`, NULL = until deleted on request). Nothing is
  deleted automatically: the monitor reports engagements past retention.
* An owner places and releases legal holds; an active hold blocks deletion.
* The engagement's lead requests deletion of a closed engagement; an owner, who is
  never the requester, approves or rejects it; either may cancel before execution.
* `sentinel.purge_engagement` (operator only, after a cooling-off period) deletes
  every row of the engagement from every engagement-scoped table — raw evidence,
  derived artifacts, observations, findings, reports, runs, tasks, model usage —
  and the engagement itself, keeping only the request with a tombstone (row counts
  and a digest of the deleted evidence hashes, no client content), the list of
  stored objects to remove, the budget ledger (amounts only) and the audit chain.

Owners can see requests and holds, not engagements: the request names the
engagement by ID, as the product's owner role has no implied engagement access.
"""

from alembic import op

revision = "0060_retention"
down_revision = "0059_export_records"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
# Engagement-scoped tables kept by a purge: the request itself and the budget ledger
# (amounts already spent; no content).
KEEP = ("deletion_requests", "budget_reservations")

ENGAGEMENT_GUARD = """
CREATE OR REPLACE FUNCTION sentinel.protect_engagement() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'engagements cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.lead_id, NEW.name, NEW.assessment_type,
           NEW.idempotency_key, NEW.request_digest, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.lead_id, OLD.name, OLD.assessment_type,
           OLD.idempotency_key, OLD.request_digest, OLD.created_at)
    THEN
        RAISE EXCEPTION 'engagement identity is immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'engagement version must advance by one' USING ERRCODE = '23514';
    END IF;
    IF NEW.closed_at IS DISTINCT FROM OLD.closed_at AND NEW.status <> 'closed' THEN
        RAISE EXCEPTION 'closed_at is set only by closing' USING ERRCODE = '23514';
    END IF;

    IF OLD.status IN ('draft', 'active') AND NEW.status = 'stopped' THEN
        NEW.stopped_at := now();
        RETURN NEW;
    END IF;
    -- Resuming returns to draft; the caller must also revoke the approved scope.
    IF OLD.status = 'stopped' AND NEW.status = 'draft'
       AND NEW.stopped_by IS NULL AND NEW.stop_reason IS NULL
    THEN
        NEW.stopped_at := NULL;
        RETURN NEW;
    END IF;
    -- Closing is terminal: no further work, no further transitions.
    IF OLD.status IN ('draft', 'active', 'stopped') AND NEW.status = 'closed' THEN
        -- The stop flag describes a stopped engagement only (ck_engagement_stop_state);
        -- closed is its own terminal state, checked wherever work is authorized. The
        -- stop itself stays in the audit trail.
        NEW.closed_at := now();
        NEW.stop_flag := false;
        NEW.stopped_by := NULL;
        NEW.stopped_at := NULL;
        NEW.stop_reason := NULL;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'invalid engagement transition' USING ERRCODE = '23514';
END $$;
"""

FUNCTIONS = f"""
CREATE FUNCTION sentinel.is_org_owner() RETURNS boolean
LANGUAGE sql STABLE SET search_path TO pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        JOIN sentinel.organizations AS organization ON organization.id = membership.org_id
        WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
          AND membership.role = 'owner' AND organization.status = 'active')
$$;

CREATE FUNCTION sentinel.active_hold(p_engagement uuid) RETURNS boolean
LANGUAGE sql STABLE SET search_path TO pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM sentinel.legal_holds
                   WHERE engagement_id = p_engagement AND released_at IS NULL)
$$;

CREATE FUNCTION sentinel.set_retention_days(p_days integer) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
BEGIN
    IF NOT sentinel.is_org_owner() THEN
        RAISE EXCEPTION 'not_permitted' USING ERRCODE = '42501';
    END IF;
    UPDATE sentinel.organizations SET retention_days = p_days WHERE id = {TENANT};
END $$;

CREATE FUNCTION sentinel.place_legal_hold(p_engagement uuid, p_reason text)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
DECLARE hold uuid;
BEGIN
    IF NOT sentinel.is_org_owner() THEN
        RAISE EXCEPTION 'not_permitted' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM sentinel.engagements
    WHERE id = p_engagement AND org_id = {TENANT} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'engagement_not_found' USING ERRCODE = 'P0002';
    END IF;
    IF sentinel.active_hold(p_engagement) THEN
        RAISE EXCEPTION 'legal_hold_exists' USING ERRCODE = '23505';
    END IF;
    INSERT INTO sentinel.legal_holds (org_id, engagement_id, placed_by, reason)
    VALUES ({TENANT}, p_engagement, {ACTOR}, p_reason) RETURNING id INTO hold;
    RETURN hold;
END $$;

CREATE FUNCTION sentinel.release_legal_hold(p_hold uuid, p_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
BEGIN
    IF NOT sentinel.is_org_owner() THEN
        RAISE EXCEPTION 'not_permitted' USING ERRCODE = '42501';
    END IF;
    UPDATE sentinel.legal_holds
    SET released_by = {ACTOR}, released_at = now(), release_reason = p_reason
    WHERE id = p_hold AND org_id = {TENANT} AND released_at IS NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'legal_hold_not_found' USING ERRCODE = 'P0002';
    END IF;
END $$;

CREATE FUNCTION sentinel.request_deletion(p_engagement uuid, p_reason text)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
DECLARE request uuid;
BEGIN
    -- Only the engagement's own lead (as a lead member), on a closed engagement.
    PERFORM 1 FROM sentinel.engagements AS engagement
    JOIN sentinel.memberships AS membership
      ON membership.org_id = engagement.org_id AND membership.user_id = engagement.lead_id
    WHERE engagement.id = p_engagement AND engagement.org_id = {TENANT}
      AND engagement.lead_id = {ACTOR} AND membership.role = 'lead'
    FOR UPDATE OF engagement;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'engagement_not_found' USING ERRCODE = 'P0002';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM sentinel.engagements
                   WHERE id = p_engagement AND status = 'closed') THEN
        RAISE EXCEPTION 'engagement_not_closed' USING ERRCODE = '55000';
    END IF;
    IF sentinel.active_hold(p_engagement) THEN
        RAISE EXCEPTION 'legal_hold_active' USING ERRCODE = '55000';
    END IF;
    IF EXISTS (SELECT 1 FROM sentinel.deletion_requests
               WHERE engagement_id = p_engagement
                 AND (decision IS NULL OR decision = 'approved')) THEN
        RAISE EXCEPTION 'deletion_already_requested' USING ERRCODE = '23505';
    END IF;
    INSERT INTO sentinel.deletion_requests (org_id, engagement_id, requested_by, reason)
    VALUES ({TENANT}, p_engagement, {ACTOR}, p_reason) RETURNING id INTO request;
    RETURN request;
END $$;

CREATE FUNCTION sentinel.decide_deletion(p_request uuid, p_approve boolean, p_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
DECLARE pending record;
BEGIN
    IF NOT sentinel.is_org_owner() THEN
        RAISE EXCEPTION 'not_permitted' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO pending FROM sentinel.deletion_requests
    WHERE id = p_request AND org_id = {TENANT} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'deletion_request_not_found' USING ERRCODE = 'P0002';
    END IF;
    IF pending.decision IS NOT NULL THEN
        RAISE EXCEPTION 'deletion_already_decided' USING ERRCODE = '55000';
    END IF;
    IF pending.requested_by = {ACTOR} THEN
        RAISE EXCEPTION 'requester_cannot_decide' USING ERRCODE = '42501';
    END IF;
    IF p_approve AND sentinel.active_hold(pending.engagement_id) THEN
        RAISE EXCEPTION 'legal_hold_active' USING ERRCODE = '55000';
    END IF;
    UPDATE sentinel.deletion_requests
    SET decision = CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END,
        decided_by = {ACTOR}, decided_at = now(), decision_reason = p_reason
    WHERE id = p_request;
END $$;

CREATE FUNCTION sentinel.cancel_deletion(p_request uuid, p_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
BEGIN
    UPDATE sentinel.deletion_requests
    SET decision = 'cancelled', decided_by = {ACTOR}, decided_at = now(),
        decision_reason = p_reason
    WHERE id = p_request AND org_id = {TENANT} AND executed_at IS NULL
      AND (decision IS NULL OR decision = 'approved')
      AND (requested_by = {ACTOR} OR sentinel.is_org_owner());
    IF NOT FOUND THEN
        RAISE EXCEPTION 'deletion_request_not_found' USING ERRCODE = 'P0002';
    END IF;
END $$;
"""

PURGE = f"""
CREATE FUNCTION sentinel.purge_engagement(p_request uuid, p_min_age interval)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
DECLARE
    pending record;
    target uuid;
    scoped text[];
    forced text[];
    name text;
    rows jsonb := '{{}}'::jsonb;
    blocked integer;
    affected bigint;
    keys text[];
    evidence text;
    summary jsonb;
    link record;
BEGIN
    -- Fail fast rather than queue behind live work: run in a quiet window.
    SET LOCAL lock_timeout = '10s';
    SELECT * INTO pending FROM sentinel.deletion_requests WHERE id = p_request FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'deletion_request_not_found' USING ERRCODE = 'P0002';
    END IF;
    IF pending.executed_at IS NOT NULL THEN
        RAISE EXCEPTION 'deletion_already_executed' USING ERRCODE = '55000';
    END IF;
    IF pending.decision IS DISTINCT FROM 'approved' THEN
        RAISE EXCEPTION 'deletion_not_approved' USING ERRCODE = '55000';
    END IF;
    -- The cooling-off period has a floor here, not only in the operator's command.
    IF p_min_age < interval '1 hour' THEN
        RAISE EXCEPTION 'cooling_off_too_short' USING ERRCODE = '22023';
    END IF;
    IF pending.decided_at > now() - p_min_age THEN
        RAISE EXCEPTION 'deletion_cooling_off' USING ERRCODE = '55000';
    END IF;
    target := pending.engagement_id;
    PERFORM 1 FROM sentinel.engagements
    WHERE id = target AND org_id = pending.org_id AND status = 'closed' FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'engagement_not_closed' USING ERRCODE = '55000';
    END IF;
    IF sentinel.active_hold(target) THEN
        RAISE EXCEPTION 'legal_hold_active' USING ERRCODE = '55000';
    END IF;

    SELECT coalesce(array_agg(object_key ORDER BY object_key), '{{}}'),
           encode(sha256(convert_to(coalesce(string_agg(sha256, ',' ORDER BY sha256), ''),
                                    'UTF8')), 'hex')
    INTO keys, evidence
    FROM sentinel.artifacts WHERE engagement_id = target;

    -- Every engagement-scoped table, found from the catalog so a table added later
    -- is purged too, except the request and the budget ledger.
    SELECT array_agg(c.relname ORDER BY c.relname),
           array_agg(c.relname ORDER BY c.relname) FILTER (WHERE c.relforcerowsecurity)
    INTO scoped, forced
    FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname = 'sentinel' AND c.relkind = 'r'
      AND c.relname <> ALL (ARRAY{list(KEEP)!r}::text[])
      AND EXISTS (SELECT 1 FROM pg_attribute AS a
                  WHERE a.attrelid = c.oid AND a.attname = 'engagement_id'
                    AND NOT a.attisdropped);
    forced := coalesce(forced, '{{}}');

    -- Append-only guards and forced row security would refuse the owner too. Lift
    -- them for this transaction only: ALTER TABLE holds each table exclusively until
    -- commit, and they are restored below before anyone else can see the tables.
    FOREACH name IN ARRAY scoped || ARRAY['engagements'] LOOP
        EXECUTE format('ALTER TABLE sentinel.%I DISABLE TRIGGER USER', name);
    END LOOP;
    FOREACH name IN ARRAY forced LOOP
        EXECUTE format('ALTER TABLE sentinel.%I NO FORCE ROW LEVEL SECURITY', name);
    END LOOP;

    -- Reference cycles (services <-> observations, tasks <-> approvals) cannot be
    -- deleted in any order. Break them by clearing every nullable link between two
    -- engagement tables first; a link a check constraint insists on is left, and
    -- the retry loop and the final emptiness check below still decide.
    FOR link IN
        SELECT c.conrelid::regclass AS tbl,
               array_agg(quote_ident(a.attname) || ' = NULL') AS assignments
        FROM pg_constraint AS c
        JOIN pg_namespace AS n ON n.oid = c.connamespace
        JOIN pg_attribute AS a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
        WHERE c.contype = 'f' AND n.nspname = 'sentinel' AND c.conrelid <> c.confrelid
          AND c.conrelid::regclass::text = ANY (
              SELECT 'sentinel.' || quote_ident(t) FROM unnest(scoped) AS t)
          AND c.confrelid::regclass::text = ANY (
              SELECT 'sentinel.' || quote_ident(t) FROM unnest(scoped) AS t)
          AND a.attname NOT IN ('org_id', 'engagement_id') AND NOT a.attnotnull
          -- Only links in a cycle: the referenced table also references this one.
          -- Clearing other links is needless and can collide with unique keys
          -- (methodology checks are unique per asset and service).
          AND EXISTS (SELECT 1 FROM pg_constraint AS back
                      WHERE back.contype = 'f' AND back.conrelid = c.confrelid
                        AND back.confrelid = c.conrelid)
        GROUP BY c.oid, c.conrelid
    LOOP
        BEGIN
            EXECUTE format('UPDATE %s SET %s WHERE engagement_id = $1',
                           link.tbl, array_to_string(link.assignments, ', '))
            USING target;
        EXCEPTION WHEN check_violation OR not_null_violation OR unique_violation THEN
            NULL;
        END;
    END LOOP;

    -- Delete children before parents without a hand-kept order: retry the tables a
    -- foreign key still refuses until none remain.
    FOR pass IN 1..64 LOOP
        blocked := 0;
        FOREACH name IN ARRAY scoped LOOP
            BEGIN
                EXECUTE format('DELETE FROM sentinel.%I WHERE engagement_id = $1', name)
                USING target;
                GET DIAGNOSTICS affected = ROW_COUNT;
                IF affected > 0 THEN
                    rows := jsonb_set(rows, ARRAY[name],
                        to_jsonb(coalesce((rows ->> name)::bigint, 0) + affected));
                END IF;
            EXCEPTION WHEN foreign_key_violation THEN
                blocked := blocked + 1;
            END;
        END LOOP;
        EXIT WHEN blocked = 0;
    END LOOP;
    IF blocked > 0 THEN
        RAISE EXCEPTION 'purge_blocked_by_references' USING ERRCODE = '23503';
    END IF;
    DELETE FROM sentinel.engagements WHERE id = target;

    FOREACH name IN ARRAY scoped || ARRAY['engagements'] LOOP
        EXECUTE format('ALTER TABLE sentinel.%I ENABLE TRIGGER USER', name);
    END LOOP;
    FOREACH name IN ARRAY forced LOOP
        EXECUTE format('ALTER TABLE sentinel.%I FORCE ROW LEVEL SECURITY', name);
    END LOOP;

    -- Nothing of the engagement may remain anywhere it was scoped.
    FOREACH name IN ARRAY scoped LOOP
        EXECUTE format('SELECT count(*) FROM sentinel.%I WHERE engagement_id = $1', name)
        INTO affected USING target;
        IF affected > 0 THEN
            RAISE EXCEPTION 'purge_incomplete' USING ERRCODE = 'XX000';
        END IF;
    END LOOP;

    summary := jsonb_build_object(
        'engagement_id', target,
        'rows_deleted', rows,
        'objects', coalesce(array_length(keys, 1), 0),
        'evidence_sha256_digest', evidence,
        'executed_at', now());
    INSERT INTO sentinel.purged_objects (request_id, org_id, object_key)
    SELECT p_request, pending.org_id, key FROM unnest(keys) AS key;
    UPDATE sentinel.deletion_requests
    SET executed_at = now(), tombstone = summary
    WHERE id = p_request;
    INSERT INTO sentinel.audit_events
        (id, org_id, actor_id, action, object_type, object_id, outcome, reason,
         correlation_id)
    VALUES (gen_random_uuid(), pending.org_id, pending.decided_by, 'engagement.purged', 'engagement',
            target::text, 'success',
            format('deletion request %s; %s object(s)', p_request,
                   coalesce(array_length(keys, 1), 0)),
            gen_random_uuid());
    RETURN summary;
END $$;

CREATE FUNCTION sentinel.mark_object_purged(p_request uuid, p_key text)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path TO pg_catalog AS $$
    UPDATE sentinel.purged_objects SET deleted_at = now()
    WHERE request_id = p_request AND object_key = p_key AND deleted_at IS NULL
$$;
"""

GUARDS = """
CREATE FUNCTION sentinel.protect_legal_hold() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog AS $$
BEGIN
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'legal holds cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF OLD.released_at IS NOT NULL
       OR ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.placed_by, NEW.reason,
              NEW.placed_at)
          IS DISTINCT FROM
          ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.placed_by, OLD.reason,
              OLD.placed_at)
       OR NEW.released_at IS NULL OR NEW.released_by IS NULL
    THEN
        RAISE EXCEPTION 'a legal hold can only be released, once' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION sentinel.protect_deletion_request() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog AS $$
BEGIN
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'deletion requests cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.requested_by, NEW.reason,
           NEW.requested_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.requested_by, OLD.reason,
           OLD.requested_at)
       OR OLD.executed_at IS NOT NULL
    THEN
        RAISE EXCEPTION 'deletion request is immutable' USING ERRCODE = '23514';
    END IF;
    -- pending -> approved | rejected | cancelled; approved -> cancelled | executed.
    IF OLD.decision IS NULL AND NEW.decision IN ('approved', 'rejected', 'cancelled')
       AND NEW.executed_at IS NULL THEN
        RETURN NEW;
    END IF;
    IF OLD.decision = 'approved' AND NEW.decision = 'cancelled'
       AND NEW.executed_at IS NULL THEN
        RETURN NEW;
    END IF;
    IF OLD.decision = 'approved' AND NEW.decision = 'approved'
       AND NEW.executed_at IS NOT NULL AND NEW.tombstone IS NOT NULL
       AND ROW(NEW.decided_by, NEW.decided_at, NEW.decision_reason)
           IS NOT DISTINCT FROM ROW(OLD.decided_by, OLD.decided_at, OLD.decision_reason)
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'invalid deletion request transition' USING ERRCODE = '23514';
END $$;
"""

OWNER_READ = (
    "engagements",
    "memberships",
    "organizations",
    "legal_holds",
    "deletion_requests",
)


def upgrade() -> None:
    op.execute("ALTER TABLE sentinel.engagements ADD COLUMN closed_at timestamptz")
    op.execute(
        "ALTER TABLE sentinel.engagements ADD CONSTRAINT ck_engagement_closed "
        "CHECK ((status = 'closed') = (closed_at IS NOT NULL))"
    )
    op.execute(ENGAGEMENT_GUARD)
    op.execute(
        "ALTER TABLE sentinel.organizations ADD COLUMN retention_days integer "
        "CONSTRAINT ck_organization_retention CHECK (retention_days BETWEEN 1 AND 3650)"
    )
    op.execute("""
        CREATE TABLE sentinel.legal_holds (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id uuid NOT NULL REFERENCES sentinel.organizations (id),
            engagement_id uuid NOT NULL,
            placed_by uuid NOT NULL REFERENCES sentinel.users (id),
            reason varchar(500) NOT NULL CHECK (length(btrim(reason)) > 0),
            placed_at timestamptz NOT NULL DEFAULT now(),
            released_by uuid REFERENCES sentinel.users (id),
            released_at timestamptz,
            release_reason varchar(500),
            CONSTRAINT ck_legal_hold_release
                CHECK ((released_at IS NULL) = (released_by IS NULL)),
            FOREIGN KEY (org_id, engagement_id)
                REFERENCES sentinel.engagements (org_id, id)
        )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_legal_hold_active ON sentinel.legal_holds "
        "(engagement_id) WHERE released_at IS NULL"
    )
    op.execute("""
        CREATE TABLE sentinel.deletion_requests (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id uuid NOT NULL REFERENCES sentinel.organizations (id),
            engagement_id uuid NOT NULL,
            requested_by uuid NOT NULL REFERENCES sentinel.users (id),
            reason varchar(500) NOT NULL CHECK (length(btrim(reason)) > 0),
            requested_at timestamptz NOT NULL DEFAULT now(),
            decision varchar(9)
                CHECK (decision IN ('approved', 'rejected', 'cancelled')),
            decided_by uuid REFERENCES sentinel.users (id),
            decided_at timestamptz,
            decision_reason varchar(500),
            executed_at timestamptz,
            tombstone jsonb,
            CONSTRAINT ck_deletion_decided
                CHECK ((decision IS NULL) = (decided_by IS NULL)
                       AND (decision IS NULL) = (decided_at IS NULL)),
            CONSTRAINT ck_deletion_executed
                CHECK ((executed_at IS NULL) = (tombstone IS NULL)
                       AND (executed_at IS NULL OR decision = 'approved')),
            CONSTRAINT ck_deletion_two_people
                CHECK (decision IS NULL OR decision = 'cancelled'
                       OR decided_by <> requested_by)
        )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_deletion_open ON sentinel.deletion_requests "
        "(engagement_id) WHERE decision IS NULL OR decision = 'approved'"
    )
    op.execute("""
        CREATE TABLE sentinel.purged_objects (
            request_id uuid NOT NULL REFERENCES sentinel.deletion_requests (id),
            org_id uuid NOT NULL REFERENCES sentinel.organizations (id),
            object_key varchar(101) NOT NULL,
            deleted_at timestamptz,
            PRIMARY KEY (request_id, object_key)
        )
    """)
    op.execute(GUARDS)
    op.execute("""
        CREATE TRIGGER legal_hold_guard BEFORE UPDATE OR DELETE ON sentinel.legal_holds
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_legal_hold()
    """)
    op.execute("""
        CREATE TRIGGER deletion_request_guard BEFORE UPDATE OR DELETE
        ON sentinel.deletion_requests
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_deletion_request()
    """)
    op.execute(FUNCTIONS)
    op.execute(PURGE)
    for name, args in (
        ("is_org_owner", ""),
        ("active_hold", "uuid"),
        ("set_retention_days", "integer"),
        ("place_legal_hold", "uuid, text"),
        ("release_legal_hold", "uuid, text"),
        ("request_deletion", "uuid, text"),
        ("decide_deletion", "uuid, boolean, text"),
        ("cancel_deletion", "uuid, text"),
        ("purge_engagement", "uuid, interval"),
        ("mark_object_purged", "uuid, text"),
        ("protect_legal_hold", ""),
        ("protect_deletion_request", ""),
    ):
        op.execute(f"REVOKE ALL ON FUNCTION sentinel.{name}({args}) FROM PUBLIC")
    # The application asks; only the operator's owner login purges.
    for name, args in (
        ("set_retention_days", "integer"),
        ("place_legal_hold", "uuid, text"),
        ("release_legal_hold", "uuid, text"),
        ("request_deletion", "uuid, text"),
        ("decide_deletion", "uuid, boolean, text"),
        ("cancel_deletion", "uuid, text"),
    ):
        op.execute(
            f"GRANT EXECUTE ON FUNCTION sentinel.{name}({args}) TO sentinel_runtime"
        )
    # The definer functions run as the owner, which forced row security also binds.
    for table in OWNER_READ:
        op.execute(
            f"CREATE POLICY retention_owner_{table} ON sentinel.{table} "
            "FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true)"
        )
    for table in ("legal_holds", "deletion_requests", "purged_objects"):
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel.{table} FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY retention_owner_purged_objects ON sentinel.purged_objects "
        "FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true)"
    )
    op.execute("GRANT SELECT ON sentinel.legal_holds TO sentinel_runtime")
    op.execute("GRANT SELECT ON sentinel.deletion_requests TO sentinel_runtime")
    op.execute(f"""
        CREATE POLICY read_legal_holds ON sentinel.legal_holds
        FOR SELECT TO sentinel_runtime
        USING (org_id = {TENANT} AND (sentinel.is_org_owner() OR EXISTS (
            SELECT 1 FROM sentinel.engagements AS engagement
            WHERE engagement.id = legal_holds.engagement_id)))
    """)
    op.execute(f"""
        CREATE POLICY read_deletion_requests ON sentinel.deletion_requests
        FOR SELECT TO sentinel_runtime
        USING (org_id = {TENANT}
               AND (sentinel.is_org_owner() OR requested_by = {ACTOR}))
    """)
    op.execute("GRANT EXECUTE ON FUNCTION sentinel.is_org_owner() TO sentinel_runtime")
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.active_hold(uuid) TO sentinel_runtime"
    )
    # The lead closes their own engagement through the existing control policy.
    op.execute("GRANT UPDATE (closed_at) ON sentinel.engagements TO sentinel_runtime")


def downgrade() -> None:
    # Dropping these tables would silently lift legal holds and forget approved
    # deletions. Refuse while any exist; restore or fix forward instead.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM sentinel.legal_holds WHERE released_at IS NULL)
               OR EXISTS (SELECT 1 FROM sentinel.deletion_requests
                          WHERE executed_at IS NULL
                            AND (decision IS NULL OR decision = 'approved')) THEN
                RAISE EXCEPTION 'downgrade refused: active legal holds or pending '
                    'deletion requests would be lost (docs/operations/runbooks.md)';
            END IF;
        END $$;
    """)
    for name, args in (
        ("mark_object_purged", "uuid, text"),
        ("purge_engagement", "uuid, interval"),
        ("cancel_deletion", "uuid, text"),
        ("decide_deletion", "uuid, boolean, text"),
        ("request_deletion", "uuid, text"),
        ("release_legal_hold", "uuid, text"),
        ("place_legal_hold", "uuid, text"),
        ("set_retention_days", "integer"),
    ):
        op.execute(f"DROP FUNCTION sentinel.{name}({args})")
    for table in OWNER_READ:
        op.execute(f"DROP POLICY IF EXISTS retention_owner_{table} ON sentinel.{table}")
    op.execute("DROP TABLE sentinel.purged_objects")
    op.execute("DROP TABLE sentinel.deletion_requests")
    op.execute("DROP TABLE sentinel.legal_holds")
    op.execute("DROP FUNCTION sentinel.protect_deletion_request()")
    op.execute("DROP FUNCTION sentinel.protect_legal_hold()")
    op.execute("DROP FUNCTION sentinel.active_hold(uuid)")
    op.execute("DROP FUNCTION sentinel.is_org_owner()")
    op.execute("ALTER TABLE sentinel.organizations DROP COLUMN retention_days")
    op.execute("ALTER TABLE sentinel.engagements DROP CONSTRAINT ck_engagement_closed")
    op.execute("ALTER TABLE sentinel.engagements DROP COLUMN closed_at")
    # The guard returns to its 0010 form (no closing transition).
    op.execute(
        ENGAGEMENT_GUARD.replace(
            """    -- Closing is terminal: no further work, no further transitions.
    IF OLD.status IN ('draft', 'active', 'stopped') AND NEW.status = 'closed' THEN
        -- The stop flag describes a stopped engagement only (ck_engagement_stop_state);
        -- closed is its own terminal state, checked wherever work is authorized. The
        -- stop itself stays in the audit trail.
        NEW.closed_at := now();
        NEW.stop_flag := false;
        NEW.stopped_by := NULL;
        NEW.stopped_at := NULL;
        NEW.stop_reason := NULL;
        RETURN NEW;
    END IF;
""",
            "",
        ).replace(
            """    IF NEW.closed_at IS DISTINCT FROM OLD.closed_at AND NEW.status <> 'closed' THEN
        RAISE EXCEPTION 'closed_at is set only by closing' USING ERRCODE = '23514';
    END IF;
""",
            "",
        )
    )
