"""Membership-scoped organization and roster reads."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.engine import Connection

from apps.api.auth import PRIVATE_HEADERS, current_session
from packages.auth.store import AuthStore, Principal
from packages.database.models import Membership, Organization, User
from packages.domain.identity import (
    MembershipRole,
    OrganizationId,
    OrganizationStatus,
    UserId,
    UserStatus,
)
from packages.domain.permissions import Permission, permits


class OrganizationSummary(BaseModel):
    id: OrganizationId
    name: str
    role: MembershipRole


class MemberSummary(BaseModel):
    id: UserId
    display_name: str
    status: UserStatus
    role: MembershipRole


def organization_access(
    connection: Connection,
    principal: Principal,
    organization_id: OrganizationId,
    permission: Permission,
) -> OrganizationSummary:
    membership = connection.execute(
        select(Organization.id, Organization.name, Membership.role)
        .select_from(Membership)
        .join(Organization, Organization.id == Membership.org_id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.org_id == organization_id,
            Membership.user_id == principal.id,
            Organization.status == OrganizationStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
    ).one_or_none()
    if membership is None:
        raise HTTPException(404, "organization unavailable", headers=PRIVATE_HEADERS)
    if not permits(membership.role, permission):
        raise HTTPException(403, "permission denied", headers=PRIVATE_HEADERS)
    return OrganizationSummary(
        id=membership.id, name=membership.name, role=membership.role
    )


def organizations_router(store: AuthStore) -> APIRouter:
    router = APIRouter(prefix="/v1/organizations")

    @router.get("/{organization_id}")
    def organization(
        request: Request, response: Response, organization_id: OrganizationId
    ) -> OrganizationSummary:
        _, principal = current_session(request, store)
        response.headers.update(PRIVATE_HEADERS)
        with store.engine.connect() as connection:
            return organization_access(
                connection, principal, organization_id, Permission.READ_ORGANIZATION
            )

    @router.get("/{organization_id}/members")
    def members(
        request: Request,
        response: Response,
        organization_id: OrganizationId,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        after: Annotated[UserId | None, Query()] = None,
    ) -> list[MemberSummary]:
        _, principal = current_session(request, store)
        response.headers.update(PRIVATE_HEADERS)
        with store.engine.connect() as connection:
            access = organization_access(
                connection, principal, organization_id, Permission.LIST_MEMBERS
            )
            query = (
                select(User.id, User.display_name, User.status, Membership.role)
                .select_from(Membership)
                .join(User, User.id == Membership.user_id)
                .where(Membership.org_id == access.id)
                .order_by(Membership.user_id)
                .limit(limit)
            )
            if after is not None:
                query = query.where(Membership.user_id > after)
            return [
                MemberSummary.model_validate(row)
                for row in connection.execute(query).mappings()
            ]

    return router
