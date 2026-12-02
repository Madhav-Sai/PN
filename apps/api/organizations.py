"""Membership-scoped organization and roster reads."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS, current_session
from packages.auth.store import AuthStore
from packages.database.models import Membership, User
from packages.database.tenant import member_organizations
from packages.domain.identity import MembershipRole, OrganizationId, UserId, UserStatus
from packages.domain.permissions import ROLE_PERMISSIONS, Permission


class OrganizationSummary(BaseModel):
    id: OrganizationId
    name: str
    role: MembershipRole


class MyOrganization(OrganizationSummary):
    # What the interface may offer. Every request is still authorized by the server.
    permissions: list[Permission]


class MemberSummary(BaseModel):
    id: UserId
    display_name: str
    status: UserStatus
    role: MembershipRole


def organizations_router(store: AuthStore, engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/v1/organizations")

    @router.get("")
    def mine(request: Request, response: Response) -> list[MyOrganization]:
        """The caller's active organizations, with role and permissions, for selection."""
        response.headers.update(PRIVATE_HEADERS)
        _, principal = current_session(request, store)
        return [
            MyOrganization(
                id=membership.org_id,
                name=membership.name,
                role=membership.role,
                permissions=sorted(
                    ROLE_PERMISSIONS[membership.role], key=lambda p: p.value
                ),
            )
            for membership in member_organizations(engine, principal.id)
        ]

    @router.get("/{organization_id}")
    def organization(
        request: Request, response: Response, organization_id: OrganizationId
    ) -> OrganizationSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, organization_id, Permission.READ_ORGANIZATION
        ) as (_, access, _):
            return OrganizationSummary(
                id=access.org_id, name=access.name, role=access.role
            )

    @router.get("/{organization_id}/members")
    def members(
        request: Request,
        response: Response,
        organization_id: OrganizationId,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        after: Annotated[UserId | None, Query()] = None,
    ) -> list[MemberSummary]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, organization_id, Permission.LIST_MEMBERS
        ) as (
            connection,
            access,
            _,
        ):
            query = (
                select(User.id, User.display_name, User.status, Membership.role)
                .select_from(Membership)
                .join(User, User.id == Membership.user_id)
                .where(Membership.org_id == access.org_id)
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
