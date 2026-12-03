"""Shared session, CSRF and tenant authorization for API endpoints."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException, Request
from sqlalchemy.engine import Connection, Engine

from apps.api.auth import PRIVATE_HEADERS, current_session, require_csrf
from packages.auth.store import AuthStore, Principal
from packages.database.audit import record_denial
from packages.database.tenant import (
    OrganizationUnavailable,
    TenantMembership,
    tenant_transaction,
)
from packages.domain.identity import OrganizationId
from packages.domain.permissions import Permission, permits


@contextmanager
def organization_access(
    request: Request,
    store: AuthStore,
    engine: Engine,
    org_id: OrganizationId,
    permission: Permission,
    *,
    csrf_origin: str | None = None,
    isolation: str | None = None,
) -> Iterator[tuple[Connection, TenantMembership, Principal]]:
    _, principal = current_session(request, store)
    if csrf_origin is not None:
        require_csrf(request, principal, csrf_origin)
    denied = HTTPException(403, "permission denied", headers=PRIVATE_HEADERS)
    try:
        with tenant_transaction(engine, principal.id, org_id, isolation=isolation) as (
            connection,
            access,
        ):
            if not permits(access.role, permission):
                raise denied
            yield connection, access, principal
    except OrganizationUnavailable:
        raise HTTPException(
            404, "organization unavailable", headers=PRIVATE_HEADERS
        ) from None
    except HTTPException as error:
        if error is denied:
            # The request transaction rolled back, so the denial is written separately.
            record_denial(
                engine,
                org_id=org_id,
                actor=principal.id,
                action="access.denied",
                object_type="permission",
                object_id=permission.value,
                reason="role lacks permission",
            )
        raise
