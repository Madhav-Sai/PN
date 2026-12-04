"""Revoked evidence leaves the inventory (H-09 review, Major).

After 0063, revoked evidence could not be cited again, but what had been imported
from it stayed in use: its observations and relationships still fed the asset
pages, check planning, suggestions and the AI evidence given to workers.

* A restrictive row policy hides observations and relationships whose artifact is
  revoked from every non-superuser reader, the definer functions included, so no
  query can forget the filter. The rows are kept (retention removes them).
* New observations or relationships from a revoked artifact are refused, which
  stops an import that was already running when the artifact was revoked.
* The citation trigger now takes a share lock on the artifact row, so a citation
  cannot commit alongside a revocation that is in progress.
"""

from alembic import op

revision = "0065_revoked_inventory"
down_revision = "0064_snapshot_scope_status"
branch_labels = None
depends_on = None

HIDDEN = ("observations", "relationships")
NOT_REVOKED = (
    "NOT EXISTS (SELECT 1 FROM sentinel.artifacts AS a "
    "WHERE a.id = artifact_id AND a.state = 'revoked')"
)


def refuse(lock: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION sentinel.refuse_revoked_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM sentinel.artifacts
               WHERE id = NEW.artifact_id AND state = 'revoked'{lock}) THEN
        RAISE EXCEPTION 'evidence_revoked' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
"""


def upgrade() -> None:
    # FOR SHARE waits for an in-progress revocation (which holds FOR UPDATE), then
    # sees its committed state.
    op.execute(refuse(" FOR SHARE"))
    for table in HIDDEN:
        op.execute(
            f"CREATE POLICY {table}_not_revoked ON sentinel.{table} "
            f"AS RESTRICTIVE FOR SELECT USING ({NOT_REVOKED})"
        )
        op.execute(f"""
            CREATE TRIGGER {table}_not_revoked BEFORE INSERT ON sentinel.{table}
            FOR EACH ROW EXECUTE FUNCTION sentinel.refuse_revoked_evidence()
        """)


def downgrade() -> None:
    for table in HIDDEN:
        op.execute(f"DROP TRIGGER {table}_not_revoked ON sentinel.{table}")
        op.execute(f"DROP POLICY {table}_not_revoked ON sentinel.{table}")
    op.execute(refuse(""))
