"""Search one organization's engagements, findings and assets.

Row-level security limits every query to what the caller may see, and each kind of
result is searched only when the caller's role may read it. The query is matched as
plain text: `%` and `_` are not wildcards.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.models import Asset, Engagement, Finding
from packages.domain.permissions import Permission, permits


class SearchHit(BaseModel):
    kind: Literal["engagement", "finding", "asset"]
    id: UUID
    title: str
    detail: str
    engagement_id: UUID


def _pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_router(store: AuthStore, engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/search")
    def search(
        request: Request,
        response: Response,
        org_id: OrgHeader,
        q: Annotated[str, Query(min_length=2, max_length=100)],
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> list[SearchHit]:
        response.headers.update(PRIVATE_HEADERS)
        like = _pattern(q.strip())
        hits: list[SearchHit] = []
        with organization_access(
            request, store, engine, org_id, Permission.READ_ORGANIZATION
        ) as (connection, access, _):
            if permits(access.role, Permission.READ_ENGAGEMENT_DRAFT):
                for engagement_row in connection.execute(
                    select(Engagement.id, Engagement.name, Engagement.status)
                    .where(Engagement.name.ilike(like, escape="\\"))
                    .order_by(Engagement.name)
                    .limit(limit)
                ):
                    hits.append(
                        SearchHit(
                            kind="engagement",
                            id=engagement_row.id,
                            title=engagement_row.name,
                            detail=f"engagement, {engagement_row.status}",
                            engagement_id=engagement_row.id,
                        )
                    )
            if permits(access.role, Permission.READ_FINDINGS):
                for finding_row in connection.execute(
                    select(
                        Finding.id,
                        Finding.title,
                        Finding.status,
                        Finding.engagement_id,
                    )
                    .where(
                        or_(
                            Finding.title.ilike(like, escape="\\"),
                            Finding.summary.ilike(like, escape="\\"),
                            Finding.cwe.ilike(like, escape="\\"),
                        )
                    )
                    .order_by(Finding.title, Finding.created_at.desc())
                    .limit(limit)
                ):
                    hits.append(
                        SearchHit(
                            kind="finding",
                            id=finding_row.id,
                            title=finding_row.title,
                            detail=f"finding, {finding_row.status}",
                            engagement_id=finding_row.engagement_id,
                        )
                    )
            if permits(access.role, Permission.READ_INVENTORY):
                for asset_row in connection.execute(
                    select(
                        Asset.id,
                        Asset.canonical_identifier,
                        Asset.scope_status,
                        Asset.engagement_id,
                    )
                    .where(Asset.canonical_identifier.ilike(like, escape="\\"))
                    .order_by(Asset.canonical_identifier, Asset.created_at.desc())
                    .limit(limit)
                ):
                    hits.append(
                        SearchHit(
                            kind="asset",
                            id=asset_row.id,
                            title=asset_row.canonical_identifier,
                            detail=f"asset, {asset_row.scope_status.replace('_', ' ')}",
                            engagement_id=asset_row.engagement_id,
                        )
                    )
        return hits[: limit * 3]

    return router
