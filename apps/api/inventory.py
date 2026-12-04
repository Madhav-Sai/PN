"""Inventory reads: assets with effective scope, services, aliases and provenance."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.engine import Connection, Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.audit import record_event
from packages.database.inventory import acknowledge_quarantine, service_labels
from packages.database.models import (
    Asset,
    AssetAlias,
    Engagement,
    Observation,
    Relationship,
    Service,
)
from packages.domain.identity import EngagementId
from packages.domain.permissions import Permission

type ScopeFilter = Literal["in_scope", "out_of_scope", "excluded", "unscoped"]
EFFECTIVE = func.sentinel.effective_scope_status(
    Asset.scope_status, Asset.scope_valid_from, Asset.scope_valid_until
)


class AssetSummary(BaseModel):
    id: UUID
    canonical_identifier: str
    asset_type: str
    scope_status: str
    stored_scope_status: str
    scope_review: str
    first_seen: datetime | None
    last_seen: datetime | None
    service_count: int


class AssetPage(BaseModel):
    items: list[AssetSummary]
    next_after: UUID | None


class LabelOut(BaseModel):
    name: str | None
    product: str | None
    version: str | None
    observation_ids: list[UUID]


class ObservationOut(BaseModel):
    id: UUID
    artifact_id: UUID
    source_observation_id: str
    parser: str
    parser_version: str
    state: str | None
    observed_at: datetime | None
    locator: str


class ServiceOut(BaseModel):
    id: UUID
    protocol: str
    port: int
    current_observation_id: UUID | None
    labels: list[LabelOut]
    observations: list[ObservationOut]
    # False when every observation of this service came from revoked evidence
    # (H-09): the port is still listed, but nothing usable supports it.
    usable_evidence: bool = True


class AliasOut(BaseModel):
    alias_type: str
    alias: str
    confidence: str
    artifact_id: UUID
    locator: str


class RelationshipOut(BaseModel):
    other_asset_id: UUID
    relationship_type: str
    evidence: str
    confidence: str
    artifact_id: UUID


class AssetDetail(AssetSummary):
    scope_revision_id: UUID | None
    services: list[ServiceOut]
    aliases: list[AliasOut]
    relationships: list[RelationshipOut]


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["acknowledged"]


def _summaries(
    connection: Connection, condition: object, limit: int
) -> list[AssetSummary]:
    services = (
        select(func.count())
        .where(Service.asset_id == Asset.id)
        .correlate(Asset)
        .scalar_subquery()
    )
    rows = connection.execute(
        select(
            Asset.id,
            Asset.canonical_identifier,
            Asset.asset_type,
            EFFECTIVE.label("scope_status"),
            Asset.scope_status.label("stored_scope_status"),
            Asset.scope_review,
            Asset.first_seen,
            Asset.last_seen,
            services.label("service_count"),
        )
        .where(condition)  # type: ignore[arg-type]
        .order_by(Asset.id)
        .limit(limit)
    ).mappings()
    return [AssetSummary.model_validate(row) for row in rows]


def inventory_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/engagements/{engagement_id}/assets")
    def assets(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
        scope: ScopeFilter | None = None,
        review: Literal["pending", "acknowledged", "not_required"] | None = None,
        port: Annotated[int | None, Query(ge=0, le=65535)] = None,
        protocol: Literal["tcp", "udp", "sctp", "ip"] | None = None,
        after: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> AssetPage:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_INVENTORY
        ) as (connection, _, _):
            visible = connection.scalar(
                select(Engagement.id).where(Engagement.id == engagement_id)
            )
            if visible is None:
                raise HTTPException(
                    404, "engagement unavailable", headers=PRIVATE_HEADERS
                )
            conditions = [Asset.engagement_id == engagement_id]
            if scope is not None:
                conditions.append(EFFECTIVE == scope)
            if review is not None:
                conditions.append(Asset.scope_review == review)
            if port is not None or protocol is not None:
                service = [Service.asset_id == Asset.id]
                if port is not None:
                    service.append(Service.port == port)
                if protocol is not None:
                    service.append(Service.protocol == protocol)
                conditions.append(exists().where(and_(*service)))
            if after is not None:
                conditions.append(Asset.id > after)
            items = _summaries(connection, and_(*conditions), limit + 1)
            return AssetPage(
                items=items[:limit],
                next_after=items[limit - 1].id if len(items) > limit else None,
            )

    @router.get("/v1/assets/{asset_id}")
    def asset(
        request: Request, response: Response, asset_id: UUID, org_id: OrgHeader
    ) -> AssetDetail:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_INVENTORY
        ) as (connection, _, _):
            summaries = _summaries(connection, Asset.id == asset_id, 1)
            if not summaries:
                raise HTTPException(404, "asset unavailable", headers=PRIVATE_HEADERS)
            revision = connection.scalar(
                select(Asset.scope_revision_id).where(Asset.id == asset_id)
            )
            services = []
            for row in connection.execute(
                select(
                    Service.id,
                    Service.protocol,
                    Service.port,
                    Service.current_observation_id,
                )
                .where(Service.asset_id == asset_id)
                .order_by(Service.protocol, Service.port)
            ):
                observations = connection.execute(
                    select(
                        Observation.id,
                        Observation.artifact_id,
                        Observation.source_observation_id,
                        Observation.parser,
                        Observation.parser_version,
                        Observation.state,
                        Observation.observed_at,
                        Observation.locator,
                    )
                    .where(Observation.service_id == row.id)
                    .order_by(
                        Observation.observed_at.desc().nulls_last(), Observation.id
                    )
                ).mappings()
                seen = [ObservationOut.model_validate(o) for o in observations]
                services.append(
                    ServiceOut(
                        id=row.id,
                        protocol=row.protocol,
                        port=row.port,
                        current_observation_id=row.current_observation_id,
                        labels=[
                            LabelOut(
                                name=label.name,
                                product=label.product,
                                version=label.version,
                                observation_ids=list(label.observation_ids),
                            )
                            for label in service_labels(connection, row.id)
                        ],
                        observations=seen,
                        usable_evidence=bool(seen),
                    )
                )
            aliases = connection.execute(
                select(
                    AssetAlias.alias_type,
                    AssetAlias.alias,
                    AssetAlias.confidence,
                    AssetAlias.artifact_id,
                    AssetAlias.locator,
                )
                .where(AssetAlias.asset_id == asset_id)
                .order_by(
                    AssetAlias.alias_type, AssetAlias.alias, AssetAlias.artifact_id
                )
            ).mappings()
            relationships = connection.execute(
                select(Relationship).where(
                    or_(
                        Relationship.from_asset_id == asset_id,
                        Relationship.to_asset_id == asset_id,
                    )
                )
            ).all()
            return AssetDetail(
                **summaries[0].model_dump(),
                scope_revision_id=revision,
                services=services,
                aliases=[AliasOut.model_validate(a) for a in aliases],
                relationships=[
                    RelationshipOut(
                        other_asset_id=r.to_asset_id
                        if r.from_asset_id == asset_id
                        else r.from_asset_id,
                        relationship_type=r.relationship_type,
                        evidence=r.evidence,
                        confidence=r.confidence,
                        artifact_id=r.artifact_id,
                    )
                    for r in relationships
                ],
            )

    @router.post("/v1/assets/{asset_id}/scope-review")
    def review(
        request: Request,
        response: Response,
        asset_id: UUID,
        body: ReviewInput,
        org_id: OrgHeader,
    ) -> AssetSummary:
        """Record that an out-of-scope asset was reviewed. It never brings it into scope."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.REVIEW_SCOPE,
            csrf_origin=origin,
        ) as (connection, access, principal):
            summaries = _summaries(connection, Asset.id == asset_id, 1)
            if not summaries:
                raise HTTPException(404, "asset unavailable", headers=PRIVATE_HEADERS)
            if not acknowledge_quarantine(connection, asset_id):
                raise HTTPException(
                    409, "asset does not need scope review", headers=PRIVATE_HEADERS
                )
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action="asset.scope_review_acknowledged",
                object_type="asset",
                object_id=asset_id,
                reason=summaries[0].stored_scope_status,
            )
            return _summaries(connection, Asset.id == asset_id, 1)[0]

    return router
