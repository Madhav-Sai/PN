"""A cited observation's locator must be its own (Q-06).

Evidence links (findings, checks, retests) that cite a parser observation also
carry a locator. It was free text, so a citation could name the right observation
and point at the wrong place in the file. Now a link that cites an observation
must carry exactly that observation's locator. Links without an observation (a
note or a whole file cited by locator) are unchanged.
"""

from alembic import op

revision = "0074_evidence_locator"
down_revision = "0073_reviewer_name"
branch_labels = None
depends_on = None

TABLES = ("evidence_links", "check_evidence", "retest_evidence")
FUNCTION = """
CREATE FUNCTION sentinel.check_evidence_locator() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
DECLARE
    recorded text;
BEGIN
    IF NEW.observation_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT locator INTO recorded FROM sentinel.observations
    WHERE id = NEW.observation_id;
    -- Not visible (revoked, or another artifact): other rules refuse it.
    IF FOUND AND recorded IS DISTINCT FROM NEW.locator THEN
        RAISE EXCEPTION 'evidence_locator_mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
"""


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute("REVOKE ALL ON FUNCTION sentinel.check_evidence_locator() FROM PUBLIC")
    for table in TABLES:
        op.execute(f"""
            CREATE TRIGGER {table}_locator BEFORE INSERT ON sentinel.{table}
            FOR EACH ROW EXECUTE FUNCTION sentinel.check_evidence_locator()
        """)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TRIGGER {table}_locator ON sentinel.{table}")
    op.execute("DROP FUNCTION sentinel.check_evidence_locator()")
