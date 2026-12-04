"""The coverage report for one engagement, shared by the API and report snapshots.

Counts follow packages/domain/coverage.py. Only the loaded catalog's checks count, and
only those for engagement-level targets or assets in scope now; the checks left out
are counted under `excluded`, so the totals reconcile. Run it in a REPEATABLE READ
transaction so its several statements see one snapshot.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.engine import Connection

from packages.database.checks import EFFECTIVE, coverage_status
from packages.database.models import Asset, MethodologyCheck
from packages.domain.coverage import ASSESSED, Coverage, asset_coverage, coverage
from packages.domain.methodology import LoadedCatalog

MAX_LIMITS = 200
OPEN_KINDS = ("blocked", "partial", "inconclusive", "not_applicable_unapproved")


def _block(result: Coverage) -> dict[str, Any]:
    return {
        "total": result.total,
        "applicable": result.applicable,
        "assessed": result.assessed,
        "completion": result.percent,
        "by_status": dict(result.by_status),
    }


def coverage_report(
    connection: Connection, engagement_id: UUID, catalog: LoadedCatalog
) -> dict[str, Any]:
    """JSON-ready coverage: totals, per category, assets, exclusions and open limits."""
    this_catalog = (MethodologyCheck.catalog_name == catalog.catalog.name) & (
        MethodologyCheck.catalog_version == catalog.catalog.version
    )
    rows = connection.execute(
        select(
            MethodologyCheck.id,
            MethodologyCheck.check_id,
            MethodologyCheck.status,
            MethodologyCheck.asset_id,
            MethodologyCheck.na_approved_by,
            MethodologyCheck.rationale,
        )
        .outerjoin(Asset, Asset.id == MethodologyCheck.asset_id)
        .where(
            MethodologyCheck.engagement_id == engagement_id,
            this_catalog,
            or_(MethodologyCheck.asset_id.is_(None), EFFECTIVE == "in_scope"),
        )
        .order_by(MethodologyCheck.id)
    ).all()
    in_scope = {
        str(row.id)
        for row in connection.execute(
            select(Asset.id).where(
                Asset.engagement_id == engagement_id, EFFECTIVE == "in_scope"
            )
        )
    }
    out_of_scope = connection.scalar(
        select(func.count())
        .select_from(MethodologyCheck)
        .join(Asset, Asset.id == MethodologyCheck.asset_id)
        .where(
            MethodologyCheck.engagement_id == engagement_id,
            this_catalog,
            EFFECTIVE != "in_scope",
        )
    )
    other_versions = connection.scalar(
        select(func.count())
        .select_from(MethodologyCheck)
        .where(MethodologyCheck.engagement_id == engagement_id, ~this_catalog)
    )

    statuses = [coverage_status(row.status, row.na_approved_by) for row in rows]
    categories: dict[str, list[str]] = {}
    for row, status in zip(rows, statuses, strict=True):
        category = catalog.catalog.check(row.check_id).category
        categories.setdefault(category, []).append(status)
    assets = asset_coverage(
        in_scope,
        {str(r.asset_id) for r in rows if r.asset_id and r.status in ASSESSED},
    )
    limits: list[dict[str, Any]] = []
    awaiting = 0
    for row in rows:
        kind = row.status
        if kind == "not_applicable" and row.na_approved_by is None:
            kind = "not_applicable_unapproved"
            awaiting += 1
        if kind not in OPEN_KINDS:
            continue
        definition = catalog.catalog.check(row.check_id)
        limits.append(
            {
                "id": str(row.id),
                "check_id": row.check_id,
                "title": definition.title,
                "category": definition.category,
                "asset_id": str(row.asset_id) if row.asset_id else None,
                "status": kind,
                "rationale": row.rationale,
                "limitation": definition.limitations,
            }
        )
    limits.sort(key=lambda item: (item["category"], item["check_id"], item["id"]))
    return {
        "checks": _block(coverage(statuses)),
        "by_category": {
            name: _block(coverage(values))
            for name, values in sorted(categories.items())
        },
        "in_scope_assets": assets.in_scope_assets,
        "assessed_assets": assets.assessed_assets,
        "asset_completion": Coverage(0, 0, 0, {}, assets.completion).percent,
        "catalog": f"{catalog.catalog.name} {catalog.catalog.version}",
        "na_awaiting_approval": awaiting,
        "excluded": {
            "out_of_scope_assets": out_of_scope or 0,
            "other_catalog_versions": other_versions or 0,
        },
        "limits": limits[:MAX_LIMITS],
        "limits_truncated": len(limits) > MAX_LIMITS,
    }
