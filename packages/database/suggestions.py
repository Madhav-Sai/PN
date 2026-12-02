"""Server side of model finding suggestions: offer only in-scope tenant evidence, and
store an accepted suggestion as an unconfirmed draft with its citations."""

import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Connection

from packages.ai.planning import clean_text
from packages.ai.suggestions import (
    EvidenceRef,
    FindingSuggestion,
    SourceRef,
    SuggestionContext,
)
from packages.database.checks import EFFECTIVE
from packages.database.findings import EvidenceInput, InstanceInput, draft_finding
from packages.database.models import Asset, Observation
from packages.domain.identity import EngagementId, OrganizationId, UserId


def evidence_context(
    connection: Connection,
    engagement_id: EngagementId,
    observation_ids: list[UUID],
    sources: tuple[SourceRef, ...] = (),
) -> SuggestionContext:
    """Resolve requested observations; anything not visible or not in scope is dropped.

    Row security limits rows to the caller's organisation; the WHERE clause limits them
    to this engagement and to assets in scope now.
    """
    rows = connection.execute(
        select(
            Observation.id,
            Observation.asset_id,
            Observation.protocol,
            Observation.port,
            Observation.state,
            Observation.service,
            Observation.locator,
            Asset.canonical_identifier,
        )
        .join(Asset, Asset.id == Observation.asset_id)
        .where(
            Observation.id.in_(observation_ids),
            Observation.engagement_id == engagement_id,
            Asset.engagement_id == engagement_id,
            EFFECTIVE == "in_scope",
        )
        .order_by(Observation.id)
    ).all()
    evidence = tuple(
        EvidenceRef(
            id=row.id,
            asset_id=row.asset_id,
            label=f"{row.canonical_identifier} {row.protocol}/{row.port}",
            excerpt=json.dumps(
                {"state": row.state, "service": row.service, "locator": row.locator},
                sort_keys=True,
            ),
        )
        for row in rows
    )
    return SuggestionContext(engagement_id, evidence, tuple(sources))


def record_suggestion(
    connection: Connection,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    actor: UserId,
    suggestion: FindingSuggestion,
) -> UUID:
    """Store a validated suggestion as a draft. Citations are re-resolved here, so a
    suggestion validated against a stale context cannot cite evidence now out of scope."""
    rows = {
        row.id: row
        for row in connection.execute(
            select(
                Observation.id,
                Observation.asset_id,
                Observation.artifact_id,
                Observation.locator,
            )
            .join(Asset, Asset.id == Observation.asset_id)
            .where(
                Observation.id.in_(suggestion.evidence_ids),
                Observation.engagement_id == engagement_id,
                EFFECTIVE == "in_scope",
            )
        )
    }
    if set(rows) != set(suggestion.evidence_ids) or not set(suggestion.asset_ids) <= {
        row.asset_id for row in rows.values()
    }:
        raise ValueError("suggestion cites evidence that is no longer available")
    summary = clean_text(suggestion.description, keep_newlines=True)
    if suggestion.recommendation:
        recommendation = clean_text(suggestion.recommendation, keep_newlines=True)
        summary = f"{summary}\n\nRecommendation: {recommendation}"
    if suggestion.cves:
        summary = f"{summary}\n\nReferenced: {', '.join(suggestion.cves)}"
    return draft_finding(
        connection,
        org_id=org_id,
        engagement_id=engagement_id,
        actor=actor,
        origin="model",
        title=clean_text(suggestion.title)[:200] or "Model suggestion",
        category="model_suggestion",
        summary=summary.strip()[:6000] or clean_text(suggestion.title),
        instances=[InstanceInput(asset_id) for asset_id in suggestion.asset_ids],
        evidence=[
            EvidenceInput(
                artifact_id=rows[item].artifact_id,
                locator=rows[item].locator,
                relation="supports",
                observation_id=item,
                note="cited by model suggestion",
            )
            for item in suggestion.evidence_ids
        ],
        cwe=suggestion.cwe,
        uncertainty=suggestion.uncertainty,
    )
