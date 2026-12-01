"""Decide whether an engagement currently has an approved, unexpired, unrevoked scope."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection

from packages.database.controls import global_stop_active, hold_global_stop_shared
from packages.database.models import Engagement, ScopeRevision
from packages.domain.identity import (
    EngagementId,
    EngagementStatus,
    ScopeRevisionId,
    ScopeRevisionStatus,
)


class ScopeDenial(StrEnum):
    ENGAGEMENT_UNAVAILABLE = "engagement_unavailable"
    ENGAGEMENT_STOPPED = "engagement_stopped"
    GLOBAL_STOP = "global_stop"
    UNAPPROVED = "scope_unapproved"
    REVOKED = "scope_revoked"
    NOT_YET_VALID = "scope_not_yet_valid"
    EXPIRED = "scope_expired"


class ScopeDenied(Exception):
    def __init__(self, reason: ScopeDenial) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass(frozen=True)
class AuthorizedScope:
    engagement_id: EngagementId
    scope_revision_id: ScopeRevisionId
    revision: int
    rules: dict[str, object]
    rules_hash: str
    starts_at: datetime
    expires_at: datetime
    checked_at: datetime


def authorized_scope(
    connection: Connection, engagement_id: EngagementId, *, lock: bool = False
) -> AuthorizedScope:
    """Return the scope in force now, or raise ScopeDenied. Denies by default.

    The caller's tenant transaction and row-level security limit which engagements
    are visible. Time comes from the database clock so every check agrees.
    """
    if lock:
        # Hold off stops (global advisory lock, engagement row lock) and scope decisions
        # (advisory lock) until commit, so this check cannot go stale before the write.
        hold_global_stop_shared(connection)
        connection.execute(
            text("SELECT pg_advisory_xact_lock_shared(hashtextextended(:key, 0))"),
            {"key": f"sentinel.scope:{engagement_id}"},
        )
    query = select(
        Engagement.status, Engagement.stop_flag, func.now().label("now")
    ).where(Engagement.id == engagement_id)
    engagement = connection.execute(
        query.with_for_update(read=True) if lock else query
    ).one_or_none()
    if engagement is None:
        raise ScopeDenied(ScopeDenial.ENGAGEMENT_UNAVAILABLE)
    if global_stop_active(connection):
        raise ScopeDenied(ScopeDenial.GLOBAL_STOP)
    if engagement.stop_flag or engagement.status in {
        EngagementStatus.STOPPED,
        EngagementStatus.CLOSED,
    }:
        raise ScopeDenied(ScopeDenial.ENGAGEMENT_STOPPED)

    # Only the newest decided revision counts: revoking it never revives an older one.
    decided = connection.execute(
        select(
            ScopeRevision.id,
            ScopeRevision.revision,
            ScopeRevision.rules,
            ScopeRevision.rules_hash,
            ScopeRevision.status,
            ScopeRevision.starts_at,
            ScopeRevision.expires_at,
        )
        .where(
            ScopeRevision.engagement_id == engagement_id,
            ScopeRevision.status != ScopeRevisionStatus.DRAFT,
        )
        .order_by(ScopeRevision.approved_at.desc(), ScopeRevision.revision.desc())
        .limit(1)
    ).one_or_none()
    if decided is None:
        raise ScopeDenied(ScopeDenial.UNAPPROVED)
    if decided.status == ScopeRevisionStatus.REVOKED:
        raise ScopeDenied(ScopeDenial.REVOKED)
    now = engagement.now
    if now < decided.starts_at:
        raise ScopeDenied(ScopeDenial.NOT_YET_VALID)
    if now >= decided.expires_at:
        raise ScopeDenied(ScopeDenial.EXPIRED)
    return AuthorizedScope(
        engagement_id=engagement_id,
        scope_revision_id=decided.id,
        revision=decided.revision,
        rules=decided.rules,
        rules_hash=decided.rules_hash,
        starts_at=decided.starts_at,
        expires_at=decided.expires_at,
        checked_at=now,
    )
