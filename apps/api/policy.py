"""Evaluate a proposed action against the engagement's authorized scope, and audit it."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.audit import Outcome as AuditOutcome
from packages.database.audit import record_event
from packages.database.controls import global_stop_active
from packages.database.scope_authorization import (
    ScopeDenial,
    ScopeDenied,
    authorized_scope,
)
from packages.domain.identity import EngagementId
from packages.domain.permissions import Permission
from packages.domain.policy import (
    POLICY_VERSION,
    Destination,
    Outcome,
    PolicyRequest,
    ScopeContext,
    evaluate,
)
from packages.domain.scope import Classification

type ActionName = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[a-z_]+$")
]
type TargetText = Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class ProposalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: ActionName
    scope_revision: Annotated[int, Field(ge=1)] | None = None
    targets: Annotated[list[TargetText], Field(max_length=100)] = Field(
        default_factory=list
    )
    data_classification: Classification = Classification.CONFIDENTIAL
    destination: Destination = Destination.LOCAL


class PolicyDecision(BaseModel):
    outcome: Outcome
    reasons: list[str]
    action_class: str | None
    policy_version: str
    scope_revision: int | None
    scope_denial: str | None


def policy_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

    @router.post("/v1/engagements/{engagement_id}/policy-decisions")
    def decide(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        proposal: ProposalInput,
        org_id: OrgHeader,
    ) -> PolicyDecision:
        """Return allow, require_approval or deny. Never performs the action itself."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.EVALUATE_POLICY,
            csrf_origin=origin,
        ) as (connection, access, principal):
            scope: ScopeContext | None = None
            scope_denial: str | None = None
            try:
                authorized = authorized_scope(connection, engagement_id)
            except ScopeDenied as denied:
                if denied.reason is ScopeDenial.ENGAGEMENT_UNAVAILABLE:
                    # Same answer for another tenant's engagement and a missing one.
                    raise HTTPException(
                        404, "engagement unavailable", headers=PRIVATE_HEADERS
                    ) from None
                scope_denial = denied.reason.value
            else:
                scope = ScopeContext.from_snapshot(
                    access.org_id,
                    engagement_id,
                    authorized.revision,
                    authorized.rules,
                )
            decision = evaluate(
                PolicyRequest(
                    action=proposal.action,
                    actor_org_id=access.org_id,
                    actor_role=access.role,
                    engagement_org_id=access.org_id,
                    engagement_id=engagement_id,
                    scope_revision=proposal.scope_revision,
                    targets=tuple(proposal.targets),
                    data_classification=proposal.data_classification,
                    destination=proposal.destination,
                ),
                scope,
                global_stop=global_stop_active(connection),
            )
            reasons = [reason.value for reason in decision.reasons]
            if scope_denial is not None:
                reasons.append(scope_denial)
            # Target strings are not stored in the audit trail; only reason codes are.
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action=f"policy.{decision.outcome.value}",
                object_type="engagement",
                object_id=engagement_id,
                object_revision=scope.revision if scope else None,
                outcome=AuditOutcome.DENIED
                if decision.outcome is Outcome.DENY
                else AuditOutcome.SUCCESS,
                reason=(f"{proposal.action}: " + ", ".join(reasons))[:500]
                if reasons
                else proposal.action,
            )
            return PolicyDecision(
                outcome=decision.outcome,
                reasons=reasons,
                action_class=decision.action_class.name
                if decision.action_class is not None
                else None,
                policy_version=POLICY_VERSION,
                scope_revision=scope.revision if scope else None,
                scope_denial=scope_denial,
            )

    return router
