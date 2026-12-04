import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, pool, text

from packages.database.connection import database_url


def test_empty_postgres_upgrade_rollback_and_upgrade_again():
    url = database_url()
    assert url.database == "pn_test"
    config = Config("alembic.ini")
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        assert "sentinel" not in inspect(engine).get_schema_names()
        command.upgrade(config, "head")
        assert "sentinel" in inspect(engine).get_schema_names()
        with engine.connect() as connection:
            assert MigrationContext.configure(connection).get_current_revision() == (
                ScriptDirectory.from_config(config).get_current_head()
            )

        # 0060's downgrade would drop an active legal hold: it must refuse (M7-09).
        with engine.begin() as connection:
            connection.execute(
                text("""
                WITH org AS (INSERT INTO sentinel.organizations (id, name)
                             VALUES (gen_random_uuid(), 'Hold org') RETURNING id),
                     person AS (INSERT INTO sentinel.users
                                (id, oidc_issuer, oidc_subject, display_name)
                                VALUES (gen_random_uuid(), 'https://id.example',
                                        'hold-subject', 'Holder') RETURNING id),
                     engagement AS (
                         INSERT INTO sentinel.engagements
                             (id, org_id, lead_id, name, assessment_type, status,
                              idempotency_key, request_digest)
                         SELECT gen_random_uuid(), org.id, person.id, 'Held', 'network',
                                'draft', 'hold-key', repeat('0', 64)
                         FROM org, person RETURNING id, org_id, lead_id)
                INSERT INTO sentinel.legal_holds (org_id, engagement_id, placed_by, reason)
                SELECT org_id, id, lead_id, 'litigation' FROM engagement
            """)
            )
        with pytest.raises(Exception, match="downgrade refused"):
            command.downgrade(config, "0059_export_records")
        with engine.begin() as connection:
            connection.execute(
                text("""
                UPDATE sentinel.legal_holds
                SET released_at = now(), released_by = placed_by
            """)
            )

        command.downgrade(config, "base")
        assert "sentinel" not in inspect(engine).get_schema_names()
        with engine.connect() as connection:
            assert MigrationContext.configure(connection).get_current_revision() is None

        command.upgrade(config, "head")
        assert "sentinel" in inspect(engine).get_schema_names()
    finally:
        engine.dispose()
