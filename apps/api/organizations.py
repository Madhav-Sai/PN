"""Membership-scoped organization and roster reads."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine

from apps.api.auth import PRIVATE_HEADERS, current_session
from packages.auth.store import AuthStore
from packages.database.models import Membership, User
from packages.database.tenant import (
    OrganizationUnavailable,
    TenantMembership,
    tenant_transaction,
)
from packages.domain.identity import MembershipRole, OrganizationId, UserId, UserStatus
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


def organizations_router(store: AuthStore, engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/v1/organizations")

    @contextmanager
    def organization_access(
        request: Request, organization_id: OrganizationId, permission: Permission
    ) -> Iterator[tuple[Connection, TenantMembership]]:
        _, principal = current_session(request, store)
        try:
            with tenant_transaction(engine, principal.id, organization_id) as (
                connection,
                access,
            ):
                if not permits(access.role, permission):
                    raise HTTPException(
                        403, "permission denied", headers=PRIVATE_HEADERS
                    )
                yield connection, access
        except OrganizationUnavailable:
            raise HTTPException(
                404, "organization unavailable", headers=PRIVATE_HEADERS
            ) from None

    @router.get("/{organization_id}")
    def organization(
        request: Request, response: Response, organization_id: OrganizationId
    ) -> OrganizationSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, organization_id, Permission.READ_ORGANIZATION
        ) as (_, access):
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
        with organization_access(request, organization_id, Permission.LIST_MEMBERS) as (
            connection,
            access,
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
