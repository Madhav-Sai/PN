"""Record and verify the append-only, hash-chained audit trail of each organization."""

from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, text
from sqlalchemy.engine import Connection, Engine

from packages.database.models import AuditEvent
from packages.database.tenant import OrganizationUnavailable, tenant_transaction
from packages.domain.identity import OrganizationId, UserId

GENESIS = "0" * 64

# Set per request by the API middleware; background work sets its own.
correlation: ContextVar[UUID | None] = ContextVar("correlation", default=None)


class Outcome(StrEnum):
    SUCCESS = "success"
    DENIED = "denied"
    FAILED = "failed"


def current_correlation() -> UUID:
    value = correlation.get()
    if value is None:
        value = uuid4()
        correlation.set(value)
    return value


def record_event(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    action: str,
    object_type: str,
    object_id: object,
    object_revision: int | None = None,
    outcome: Outcome = Outcome.SUCCESS,
    reason: str | None = None,
) -> None:
    """Append an event inside the caller's transaction, so it commits with the change.

    Sequence, time and hashes are assigned by the database and cannot be supplied.
    Never pass secrets, raw evidence or target content as a reason.
    """
    connection.execute(
        insert(AuditEvent).values(
            org_id=org_id,
            actor_id=actor,
            action=action,
            object_type=object_type,
            object_id=str(object_id),
            object_revision=object_revision,
            outcome=outcome,
            reason=reason,
            correlation_id=current_correlation(),
        )
    )


def record_denial(
    engine: Engine,
    *,
    org_id: OrganizationId,
    actor: UserId,
    action: str,
    object_type: str,
    object_id: object,
    reason: str,
) -> None:
    """Record a denied attempt in its own transaction, since the request's work rolls back."""
    try:
        with tenant_transaction(engine, actor, org_id) as (connection, _):
            record_event(
                connection,
                org_id=org_id,
                actor=actor,
                action=action,
                object_type=object_type,
                object_id=object_id,
                outcome=Outcome.DENIED,
                reason=reason,
            )
    except OrganizationUnavailable:
        # Without membership there is no tenant trail to write to.
        return


@dataclass(frozen=True)
class ChainCheck:
    events: int
    first_invalid_sequence: int | None

    @property
    def intact(self) -> bool:
        return self.first_invalid_sequence is None


def verify_chain(connection: Connection, org_id: OrganizationId) -> ChainCheck:
    """Recompute every hash and link. Detects edited, reordered or removed interior events."""
    rows = connection.execute(
        text("""
            SELECT sequence,
                   sequence = row_number() OVER (ORDER BY sequence)
                   AND previous_hash = coalesce(
                       lag(event_hash) OVER (ORDER BY sequence), :genesis)
                   AND event_hash = sentinel.audit_event_hash(
                       previous_hash, org_id, sequence, id, actor_id, action, object_type,
                       object_id, object_revision, outcome, reason, correlation_id,
                       event_time) AS valid
            FROM sentinel.audit_events
            WHERE org_id = :org
            ORDER BY sequence
        """),
        {"org": str(org_id), "genesis": GENESIS},
    ).all()
    invalid = next((row.sequence for row in rows if not row.valid), None)
    return ChainCheck(len(rows), invalid)


def latest_sequence(connection: Connection, org_id: OrganizationId) -> int:
    return connection.execute(
        select(func.coalesce(func.max(AuditEvent.sequence), 0)).where(
            AuditEvent.org_id == org_id
        )
    ).scalar_one()
