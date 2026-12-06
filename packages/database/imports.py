"""Turn a quarantined artifact into normalized inventory, keeping full provenance.

Three steps so no database transaction stays open while untrusted input is parsed:
prepare_import (read verified bytes), the isolated parser, then record_import.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection

from packages.database.artifacts import (
    ArtifactRecord,
    EngagementNotWritable,
    get_artifact,
    read_artifact,
    store_derivative,
)
from packages.database.audit import Outcome, record_event
from packages.database.controls import global_stop_active, hold_global_stop_shared
from packages.database.models import (
    Artifact,
    Asset,
    AssetAlias,
    Engagement,
    ImportAttempt,
    Relationship,
    Service,
)
from packages.database.models import Observation as ObservationRow
from packages.domain.compatibility import classify, is_format_mismatch
from packages.domain.identity import ArtifactId, ArtifactState, EngagementStatus, UserId
from packages.domain.imports import (
    ADAPTERS,
    Adapter,
    AdapterStatus,
    AdapterUnavailable,
    ParsedImport,
    adapter_for,
)
from packages.storage.objects import ObjectStore

# parser name, input bytes -> {"status", "version", "output", "error"}
type ParseRunner = Callable[[str, bytes], Mapping[str, Any]]


class ImportRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ImportSummary:
    artifact_id: ArtifactId
    state: ArtifactState
    adapter: str
    assets: int
    observations: int
    aliases: int
    reason: str | None = None
    complete: bool = False


def _timestamp(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _writable(
    connection: Connection, artifact: ArtifactRecord, *, lock: bool = False
) -> None:
    query = select(Engagement.status, Engagement.stop_flag).where(
        Engagement.id == artifact.engagement_id
    )
    if lock:
        # A stop or scope decision cannot commit between this check and the import.
        hold_global_stop_shared(connection)
        connection.execute(
            text("SELECT pg_advisory_xact_lock_shared(hashtextextended(:key, 0))"),
            {"key": f"sentinel.scope:{artifact.engagement_id}"},
        )
        query = query.with_for_update(read=True)
    engagement = connection.execute(query).one_or_none()
    if engagement is None:
        raise EngagementNotWritable(visible=False)
    if (
        engagement.stop_flag
        or engagement.status in {EngagementStatus.STOPPED, EngagementStatus.CLOSED}
        or global_stop_active(connection)
    ):
        raise EngagementNotWritable(visible=True)


def prepare_import(
    connection: Connection,
    store: ObjectStore,
    artifact_id: ArtifactId,
    adapter_name: str,
) -> tuple[ArtifactRecord, Adapter, bytes]:
    artifact = get_artifact(connection, artifact_id)
    if artifact.state is not ArtifactState.QUARANTINED:
        raise ImportRejected(f"artifact_{artifact.state.value}")
    try:
        adapter = adapter_for(adapter_name, artifact.media_type)
    except AdapterUnavailable as unavailable:
        raise ImportRejected(unavailable.reason) from None
    _writable(connection, artifact)
    _, data = read_artifact(connection, store, artifact_id)
    return artifact, adapter, data


MAX_TRANSIENT_ATTEMPTS = 3
TRANSIENT = frozenset({"timeout", "failed"})
# A ceiling on parser runs for one file; normally every enabled adapter refusing
# it ends the quarantine first (P-09 review).
MAX_UNSUPPORTED_ATTEMPTS = 20


def record_attempt(
    connection: Connection,
    *,
    artifact: ArtifactRecord,
    adapter: Adapter,
    outcome: str,
    actor: UserId,
    detail: str | None = None,
    version: str | None = None,
) -> None:
    connection.execute(
        insert(ImportAttempt).values(
            org_id=artifact.org_id,
            engagement_id=artifact.engagement_id,
            artifact_id=artifact.id,
            adapter=adapter.name,
            parser_version=version,
            outcome=outcome,
            detail=detail[:500] if detail else None,
            created_by=actor,
        )
    )


def _unsupported(
    connection: Connection,
    artifact: ArtifactRecord,
    actor: UserId,
    adapter: Adapter,
    detail: str,
    version: str | None = None,
) -> ImportSummary:
    """P-09: another tool's format, or a version outside the accepted range. Nothing
    is imported and the evidence stays quarantined for another adapter."""
    record_attempt(
        connection,
        artifact=artifact,
        adapter=adapter,
        outcome="unsupported",
        actor=actor,
        detail=detail,
        version=version,
    )
    record_event(
        connection,
        org_id=artifact.org_id,
        actor=actor,
        action="artifact.import_unsupported",
        object_type="artifact",
        object_id=artifact.id,
        outcome=Outcome.FAILED,
        reason=f"{adapter.name}: {detail}"[:500],
    )
    refused_by, tries = connection.execute(
        select(func.count(func.distinct(ImportAttempt.adapter)), func.count()).where(
            ImportAttempt.artifact_id == artifact.id,
            ImportAttempt.outcome == "unsupported",
        )
    ).one()
    # Only adapters that take this media type can refuse it.
    enabled = sum(
        1
        for a in ADAPTERS.values()
        if a.status is AdapterStatus.ENABLED and artifact.media_type in a.media_types
    )
    if refused_by >= enabled or tries >= MAX_UNSUPPORTED_ATTEMPTS:
        # Every enabled adapter refused it, or far too many tries: end the
        # quarantine (P-09 review). Repeats of one adapter do not use up the others.
        return _reject(
            connection,
            artifact,
            actor,
            adapter,
            f"unsupported by {refused_by} adapters in {tries} attempts; last: {detail}",
        )
    return ImportSummary(
        artifact.id,
        ArtifactState.QUARANTINED,
        adapter.name,
        0,
        0,
        0,
        f"unsupported: {detail}",
    )


def _reject(
    connection: Connection,
    artifact: ArtifactRecord,
    actor: UserId,
    adapter: Adapter,
    reason: str,
) -> ImportSummary:
    connection.execute(
        update(Artifact)
        .where(Artifact.id == artifact.id)
        .values(state=ArtifactState.REJECTED, state_reason=reason[:500])
    )
    record_event(
        connection,
        org_id=artifact.org_id,
        actor=actor,
        action="artifact.import_failed",
        object_type="artifact",
        object_id=artifact.id,
        outcome=Outcome.FAILED,
        reason=f"{adapter.name}: {reason}"[:500],
    )
    return ImportSummary(
        artifact.id, ArtifactState.REJECTED, adapter.name, 0, 0, 0, reason
    )


def record_import(
    connection: Connection,
    *,
    artifact_id: ArtifactId,
    adapter: Adapter,
    result: Mapping[str, Any],
    actor: UserId,
    store: ObjectStore,
) -> ImportSummary:
    """Persist a parser result atomically. Only complete, valid output is accepted."""
    locked = connection.execute(
        select(Artifact.id).where(Artifact.id == artifact_id).with_for_update()
    ).one_or_none()
    if locked is None:
        raise ImportRejected("artifact_unavailable")
    artifact = get_artifact(connection, artifact_id)
    if artifact.state is not ArtifactState.QUARANTINED:
        raise ImportRejected(f"artifact_{artifact.state.value}")
    _writable(connection, artifact, lock=True)

    status = str(result.get("status"))
    version = str(result.get("version") or "unknown")[:32]
    if status != "completed":
        error = str(result.get("error") or "parser failed")
        if status in TRANSIENT:
            record_attempt(
                connection,
                artifact=artifact,
                adapter=adapter,
                outcome=status,
                actor=actor,
                detail=error,
            )
            failures = connection.execute(
                select(func.count()).where(
                    ImportAttempt.artifact_id == artifact.id,
                    ImportAttempt.outcome.in_(TRANSIENT),
                )
            ).scalar_one()
            if failures >= MAX_TRANSIENT_ATTEMPTS:
                record_attempt(
                    connection,
                    artifact=artifact,
                    adapter=adapter,
                    outcome="retry_limit",
                    actor=actor,
                    detail=f"{failures} failed attempts",
                )
                return _reject(
                    connection,
                    artifact,
                    actor,
                    adapter,
                    f"retry_limit_reached after {failures} attempts; last {status}: {error}",
                )
            # Transient: keep the evidence quarantined so the import can be retried.
            record_event(
                connection,
                org_id=artifact.org_id,
                actor=actor,
                action="artifact.import_retryable",
                object_type="artifact",
                object_id=artifact.id,
                outcome=Outcome.FAILED,
                reason=f"{adapter.name} attempt {failures}: {status}: {error}"[:500],
            )
            return ImportSummary(
                artifact.id,
                ArtifactState.QUARANTINED,
                adapter.name,
                0,
                0,
                0,
                f"retryable {status}: {error}",
            )
        if status == "invalid_input" and is_format_mismatch(error):
            return _unsupported(connection, artifact, actor, adapter, error)
        record_attempt(
            connection,
            artifact=artifact,
            adapter=adapter,
            outcome="invalid_input",
            actor=actor,
            detail=error,
        )
        return _reject(connection, artifact, actor, adapter, f"{status}: {error}")
    try:
        parsed = ParsedImport.model_validate(result.get("output"))
    except ValidationError:
        record_attempt(
            connection,
            artifact=artifact,
            adapter=adapter,
            outcome="contract_violation",
            actor=actor,
            version=version,
        )
        return _reject(
            connection, artifact, actor, adapter, "output_contract_violation"
        )
    if parsed.input_sha256 != artifact.sha256:
        record_attempt(
            connection,
            artifact=artifact,
            adapter=adapter,
            outcome="contract_violation",
            actor=actor,
            detail="input_hash_mismatch",
            version=version,
        )
        return _reject(connection, artifact, actor, adapter, "input_hash_mismatch")
    level, compatibility = classify(adapter.name, result.get("output") or {})
    if level == "unsupported":
        return _unsupported(
            connection, artifact, actor, adapter, compatibility, version=version
        )

    # Every address the import mentions becomes (or reuses) one stable asset.
    seen: dict[str, list[datetime]] = {}
    for item in parsed.observations:
        moment = _timestamp(item.observed_at)
        seen.setdefault(item.asset, []).extend([moment] if moment else [])
    hosts = [host for host in parsed.hosts if isinstance(host.get("address"), str)]
    try:
        for host in hosts:
            address = str(host["address"])
            parsed_address = ip_address(address)
            if str(parsed_address) != address or (
                getattr(parsed_address, "ipv4_mapped", None) is not None
            ):
                # Parsers canonicalize; an IPv4-mapped form would split one host (P-03).
                raise ValueError("non-canonical host address")
            observed = host.get("observed_at")
            moment = _timestamp(observed) if isinstance(observed, str) else None
            seen.setdefault(address, []).extend([moment] if moment else [])
    except ValueError:
        return _reject(
            connection, artifact, actor, adapter, "output_contract_violation"
        )

    asset_ids: dict[str, Any] = {}
    for address, moments in sorted(seen.items()):
        statement = insert(Asset).values(
            org_id=artifact.org_id,
            engagement_id=artifact.engagement_id,
            asset_type="ip",
            canonical_identifier=address,
            first_seen=min(moments) if moments else None,
            last_seen=max(moments) if moments else None,
        )
        asset_ids[address] = connection.execute(
            statement.on_conflict_do_update(
                constraint="uq_asset_identity",
                set_={
                    "first_seen": func.least(
                        Asset.first_seen, statement.excluded.first_seen
                    ),
                    "last_seen": func.greatest(
                        Asset.last_seen, statement.excluded.last_seen
                    ),
                },
            ).returning(Asset.id)
        ).scalar_one()

    service_ids: dict[tuple[str, str, int], Any] = {}
    for item in parsed.observations:
        endpoint = (item.asset, item.protocol, item.port)
        if endpoint in service_ids:
            continue
        connection.execute(
            insert(Service)
            .values(
                org_id=artifact.org_id,
                engagement_id=artifact.engagement_id,
                asset_id=asset_ids[item.asset],
                protocol=item.protocol,
                port=item.port,
            )
            .on_conflict_do_nothing(constraint="uq_service_endpoint")
        )
        service_ids[endpoint] = connection.execute(
            select(Service.id).where(
                Service.engagement_id == artifact.engagement_id,
                Service.asset_id == asset_ids[item.asset],
                Service.protocol == item.protocol,
                Service.port == item.port,
            )
        ).scalar_one()

    if parsed.observations:
        connection.execute(
            insert(ObservationRow),
            [
                {
                    "org_id": artifact.org_id,
                    "engagement_id": artifact.engagement_id,
                    "artifact_id": artifact.id,
                    "asset_id": asset_ids[item.asset],
                    "service_id": service_ids[(item.asset, item.protocol, item.port)],
                    "source_observation_id": item.observation_id,
                    "parser": adapter.parser,
                    "parser_version": version,
                    "protocol": item.protocol,
                    "port": item.port,
                    "state": item.state,
                    "service": item.service,
                    "attributes": item.attributes,
                    "observed_at": _timestamp(item.observed_at),
                    "locator": item.locator,
                }
                for item in parsed.observations
            ],
        )

    aliases = []
    for host in hosts:
        locator = str(host.get("locator") or "/")[:256]
        names = host.get("hostnames")
        for name in names if isinstance(names, list) else []:
            if isinstance(name, str) and 0 < len(name) <= 253:
                aliases.append(("hostname", name, "medium", host, locator))
        mac = host.get("mac")
        if isinstance(mac, str) and len(mac) == 17:
            aliases.append(("mac", mac, "high", host, locator))
    if aliases:
        connection.execute(
            insert(AssetAlias).on_conflict_do_nothing(
                constraint="uq_asset_alias_source"
            ),
            [
                {
                    "org_id": artifact.org_id,
                    "engagement_id": artifact.engagement_id,
                    "asset_id": asset_ids[str(host["address"])],
                    "alias_type": kind,
                    "alias": value,
                    "artifact_id": artifact.id,
                    "locator": locator,
                    "confidence": confidence,
                }
                for kind, value, confidence, host, locator in aliases
            ],
        )

    # Each service points at its most recent observation; older ones stay linked.
    for service_id in service_ids.values():
        latest = (
            select(ObservationRow.id)
            .where(ObservationRow.service_id == service_id)
            .order_by(
                ObservationRow.observed_at.desc().nulls_last(),
                ObservationRow.created_at.desc(),
                ObservationRow.id,
            )
            .limit(1)
            .scalar_subquery()
        )
        connection.execute(
            update(Service)
            .where(Service.id == service_id)
            .values(current_observation_id=latest)
        )

    relationships = 0
    for kind, value, _, host, _ in aliases:
        mine = asset_ids[str(host["address"])]
        others = connection.scalars(
            select(AssetAlias.asset_id)
            .where(
                AssetAlias.engagement_id == artifact.engagement_id,
                AssetAlias.alias_type == kind,
                AssetAlias.alias == value,
                AssetAlias.asset_id != mine,
            )
            .distinct()
        ).all()
        for other in others:
            low, high = sorted((mine, other))
            relationships += len(
                connection.execute(
                    insert(Relationship)
                    .values(
                        org_id=artifact.org_id,
                        engagement_id=artifact.engagement_id,
                        from_asset_id=low,
                        to_asset_id=high,
                        relationship_type=f"shared_{kind}",
                        evidence=value,
                        artifact_id=artifact.id,
                        confidence="high" if kind == "mac" else "medium",
                    )
                    .on_conflict_do_nothing(constraint="uq_relationship")
                    .returning(Relationship.id)
                ).all()
            )

    # Keep the normalized output as its own artifact; the original is never rewritten.
    derived = store_derivative(
        connection,
        store,
        original=artifact,
        data=json.dumps(
            result["output"], sort_keys=True, separators=(",", ":")
        ).encode(),
        media_type="application/json",
        tool=adapter.parser,
        tool_version=version,
        reason="normalized_output",
        actor=actor,
    )
    connection.execute(
        update(Artifact)
        .where(Artifact.id == artifact.id)
        .values(state=ArtifactState.ACCEPTED)
    )
    record_attempt(
        connection,
        artifact=artifact,
        adapter=adapter,
        outcome="completed" if parsed.complete else "incomplete",
        actor=actor,
        version=version,
        detail="; ".join(
            part
            for part in (
                None
                if parsed.complete
                else "source did not record a successful finish",
                f"untested: {compatibility}" if level == "untested" else None,
            )
            if part
        )
        or None,
    )
    record_event(
        connection,
        org_id=artifact.org_id,
        actor=actor,
        action="artifact.imported",
        object_type="artifact",
        object_id=artifact.id,
        reason=(
            f"{adapter.name} v{version}: {len(asset_ids)} assets, "
            f"{len(parsed.observations)} observations, {len(service_ids)} services, "
            f"{len(aliases)} aliases, {relationships} relationships; "
            f"normalized output {derived.id}; "
            + ("complete" if parsed.complete else "INCOMPLETE source")
            + (f"; UNTESTED {compatibility}" if level == "untested" else "")
        ),
    )
    return ImportSummary(
        artifact.id,
        ArtifactState.ACCEPTED,
        adapter.name,
        len(asset_ids),
        len(parsed.observations),
        len(aliases),
        None if parsed.complete else "incomplete_source",
        parsed.complete,
    )


def import_in_progress(
    connection: Connection, artifact_id: object, window: timedelta
) -> bool:
    """True while the artifact's latest attempt is a background import queued within
    `window`. An older queued attempt counts as interrupted, so it can be retried."""
    latest = connection.execute(
        select(ImportAttempt.outcome, ImportAttempt.created_at)
        .where(ImportAttempt.artifact_id == artifact_id)
        .order_by(ImportAttempt.created_at.desc(), ImportAttempt.id.desc())
        .limit(1)
    ).first()
    return (
        latest is not None
        and latest.outcome == "queued"
        and latest.created_at > datetime.now(UTC) - window
    )
