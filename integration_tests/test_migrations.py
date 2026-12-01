from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, pool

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

        command.downgrade(config, "base")
        assert "sentinel" not in inspect(engine).get_schema_names()
        with engine.connect() as connection:
            assert MigrationContext.configure(connection).get_current_revision() is None

        command.upgrade(config, "head")
        assert "sentinel" in inspect(engine).get_schema_names()
    finally:
        engine.dispose()
