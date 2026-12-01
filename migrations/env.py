from alembic import context
from sqlalchemy import create_engine, pool

from packages.database.connection import database_url
from packages.database.models import Base


def run_migrations() -> None:
    url = database_url()
    if context.is_offline_mode():
        context.configure(dialect_name="postgresql", literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=Base.metadata,
                include_schemas=True,
                include_name=lambda name, type_, _: (
                    type_ != "schema" or name == "sentinel"
                ),
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
