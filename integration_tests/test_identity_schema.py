from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, insert, select, text
from sqlalchemy.exc import IntegrityError

from packages.database.connection import database_url
from packages.database.models import Membership, Organization, User
from packages.domain.identity import MembershipRole

ISSUER = "https://identity.example.test"


@pytest.fixture(scope="module")
def engine():
    url = database_url()
    assert url.database == "pn_test"
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    engine = create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()
        command.downgrade(config, "base")


@pytest.fixture
def connection(engine):
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()


def add_organization(connection):
    return connection.scalar(
        insert(Organization)
        .values(name="Synthetic organization")
        .returning(Organization.id)
    )


def add_user(connection, issuer=ISSUER, subject="synthetic-user"):
    return connection.scalar(
        insert(User)
        .values(oidc_issuer=issuer, oidc_subject=subject, display_name="Synthetic user")
        .returning(User.id)
    )


def test_metadata_matches_migrated_schema(engine):
    command.check(Config("alembic.ini"))


def test_membership_roles_and_uniqueness(connection):
    org_id = add_organization(connection)
    user_id = add_user(connection)
    membership = insert(Membership).values(
        org_id=org_id, user_id=user_id, role=MembershipRole.ANALYST
    )
    connection.execute(membership)
    assert connection.scalar(select(Membership.role)) is MembershipRole.ANALYST

    with pytest.raises(IntegrityError) as error, connection.begin_nested():
        connection.execute(membership)
    assert error.value.orig.sqlstate == "23505"

    other_org_id = add_organization(connection)
    connection.execute(
        insert(Membership).values(org_id=other_org_id, user_id=user_id, role="reviewer")
    )
    assert set(connection.scalars(select(Membership.role))) == {
        MembershipRole.ANALYST,
        MembershipRole.REVIEWER,
    }


def test_database_rejects_unregistered_role_and_missing_member(connection):
    org_id = add_organization(connection)
    user_id = add_user(connection)
    raw_insert = text(
        "INSERT INTO sentinel.memberships (org_id, user_id, role) VALUES (:org, :user, :role)"
    )
    with pytest.raises(IntegrityError) as role_error, connection.begin_nested():
        connection.execute(
            raw_insert, {"org": org_id, "user": user_id, "role": "model"}
        )
    assert role_error.value.orig.diag.constraint_name == "ck_membership_role"

    with pytest.raises(IntegrityError) as fk_error, connection.begin_nested():
        connection.execute(
            raw_insert, {"org": org_id, "user": uuid4(), "role": "analyst"}
        )
    assert fk_error.value.orig.sqlstate == "23503"


def test_oidc_subject_is_unique_per_issuer(connection):
    original = add_user(connection)
    other = add_user(connection, issuer="https://other-identity.example.test")
    assert original != other

    with pytest.raises(IntegrityError) as duplicate, connection.begin_nested():
        add_user(connection)
    assert duplicate.value.orig.diag.constraint_name == "uq_user_oidc_identity"

    with pytest.raises(IntegrityError) as malformed, connection.begin_nested():
        add_user(connection, subject="synthetic-üser")
    assert malformed.value.orig.diag.constraint_name == "ck_user_oidc_subject_ascii"
