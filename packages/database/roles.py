"""Build PostgreSQL pools that reject unsafe database login roles."""

from typing import Any, Literal

import psycopg
from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, Engine

DatabaseRole = Literal["sentinel_auth", "sentinel_runtime", "sentinel_worker"]
ROLES: tuple[DatabaseRole, ...] = (
    "sentinel_auth",
    "sentinel_runtime",
    "sentinel_worker",
)


def restricted_engine(url: URL, required: DatabaseRole) -> Engine:
    # A login may belong to exactly one application group.
    forbidden = [role for role in ROLES if role != required]
    engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)

    @event.listens_for(engine, "connect")
    def verify_role(connection: psycopg.Connection[Any], _: object) -> None:
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
                           AND pg_has_role(current_user, %(required)s::name, 'USAGE')
                           AND NOT EXISTS (
                               SELECT 1 FROM unnest(%(forbidden)s::name[]) AS other
                               WHERE pg_has_role(current_user, other, 'MEMBER')
                           )
                           AND NOT EXISTS (
                               SELECT 1 FROM pg_roles AS elevated
                               WHERE (elevated.rolsuper OR elevated.rolbypassrls
                                      OR elevated.rolcreaterole OR elevated.rolcreatedb
                                      OR elevated.rolreplication)
                                 AND pg_has_role(current_user, elevated.oid, 'MEMBER')
                           )
                           AND NOT has_schema_privilege(current_user, 'sentinel', 'CREATE')
                           AND NOT EXISTS (
                               SELECT 1 FROM pg_class AS relation
                               JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
                               WHERE namespace.nspname = 'sentinel'
                                 AND pg_has_role(current_user, relation.relowner, 'MEMBER')
                           )
                    FROM pg_roles WHERE rolname = current_user
                    """,
                    {"required": required, "forbidden": forbidden},
                )
                row = cursor.fetchone()
        finally:
            connection.rollback()
        if row is None or row[0] is not True:
            raise RuntimeError(f"unsafe PostgreSQL connection role for {required}")

    return engine
