"""Index observations by service (P-14).

Each import recomputes every touched service's current observation, and freshness
(P-05) and the asset pages read a service's observations. With no index on
`service_id` each of those scanned the whole table, and since 0065 every scanned
row also runs the revoked-artifact policy: quadratic in the number of
observations. The P-14 benchmark found it (a 250-asset import no longer finished
in two minutes on a database that had seen a few imports).
"""

from alembic import op

revision = "0072_observation_service_index"
down_revision = "0071_validation_not_a_copy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_sentinel_observations_service",
        "observations",
        ["service_id", "observed_at", "created_at"],
        schema="sentinel",
    )


def downgrade() -> None:
    op.drop_index("ix_sentinel_observations_service", "observations", schema="sentinel")
