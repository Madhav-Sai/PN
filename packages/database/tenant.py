"""Establish tenant scope using an authenticated actor and a verified membership."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.engine import Connection, Engine

from packages.database.models import Membership, Organization, User
from packages.domain.identity import (
    MembershipRole,
    OrganizationId,
    OrganizationStatus,
    UserId,
    UserStatus,
)


class OrganizationUnavailable(Exception):
    """The current actor has no active membership in the organization."""


@dataclass(frozen=True)
class TenantMembership:
    org_id: OrganizationId
    name: str
    role: MembershipRole


@contextmanager
def tenant_transaction(
    engine: Engine,
    actor: UserId,
    org_id: OrganizationId,
    *,
    isolation: str | None = None,
) -> Iterator[tuple[Connection, TenantMembership]]:
    """One transaction with the caller's tenant context set.

    `isolation="REPEATABLE READ"` gives every statement one snapshot, for reads that
    must reconcile (coverage counts, report snapshots).
    """
    with engine.connect() as outer:
        if isolation is not None:
            outer.execution_options(isolation_level=isolation)
        with outer.begin():
            yield from _tenant_context(outer, actor, org_id)


def _tenant_context(
    connection: Connection, actor: UserId, org_id: OrganizationId
) -> Iterator[tuple[Connection, TenantMembership]]:
    connection.execute(
        text("SELECT set_config('sentinel.user_id', :actor, true)"),
        {"actor": str(actor)},
    )
    row = connection.execute(
        select(Organization.id, Organization.name, Membership.role)
        .select_from(Membership)
        .join(Organization, Organization.id == Membership.org_id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.org_id == org_id,
            Membership.user_id == actor,
            Organization.status == OrganizationStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
    ).one_or_none()
    if row is None:
        raise OrganizationUnavailable

    connection.execute(
        text("SELECT set_config('sentinel.org_id', :org, true)"),
        {"org": str(row.id)},
    )
    yield connection, TenantMembership(row.id, row.name, row.role)


def member_organizations(engine: Engine, actor: UserId) -> list[TenantMembership]:
    """Active organizations the actor is an active member of, without a tenant set.

    Row security limits the rows to the actor's own memberships.
    """
    with engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('sentinel.user_id', :actor, true)"),
            {"actor": str(actor)},
        )
        rows = connection.execute(
            select(Organization.id, Organization.name, Membership.role)
            .select_from(Membership)
            .join(Organization, Organization.id == Membership.org_id)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.user_id == actor,
                Organization.status == OrganizationStatus.ACTIVE,
                User.status == UserStatus.ACTIVE,
            )
            .order_by(Organization.name, Organization.id)
        ).all()
    return [TenantMembership(row.id, row.name, row.role) for row in rows]
