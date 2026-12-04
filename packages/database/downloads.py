"""Single-use download grants: bound to one user, tenant and artifact, and short-lived."""

import hashlib
import re
import secrets
from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import Connection

from packages.database.artifacts import (
    ArtifactRecord,
    get_artifact,
    read_artifact,
    usable,
)
from packages.database.audit import record_event
from packages.database.models import DownloadGrant
from packages.domain.identity import (
    ArtifactId,
    OrganizationId,
    OrganizationUUID,
    UserId,
)
from packages.storage.objects import ObjectStore

DEFAULT_LIFETIME = timedelta(minutes=5)
TOKEN = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.([A-Za-z0-9_-]{43})"
)


class GrantRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def parse_token(token: str) -> tuple[OrganizationUUID, str]:
    """The tenant is carried in the token so the redeem request can open its context."""
    match = TOKEN.fullmatch(token)
    if match is None:
        raise GrantRejected("grant_invalid")
    return OrganizationUUID(UUID(match[1])), match[2]


def create_grant(
    connection: Connection,
    *,
    org_id: OrganizationId,
    artifact_id: ArtifactId,
    user: UserId,
    lifetime: timedelta = DEFAULT_LIFETIME,
) -> tuple[str, ArtifactRecord]:
    if not timedelta(0) < lifetime <= timedelta(minutes=15):
        raise ValueError("grant lifetime must be positive and at most 15 minutes")
    # Raises if not visible, or revoked (H-09).
    artifact = usable(get_artifact(connection, artifact_id))
    secret = secrets.token_urlsafe(32)
    connection.execute(
        insert(DownloadGrant).values(
            token_hash=_hash(secret),
            org_id=org_id,
            engagement_id=artifact.engagement_id,
            artifact_id=artifact.id,
            user_id=user,
            expires_at=func.now() + lifetime,
        )
    )
    return f"{org_id}.{secret}", artifact


def redeem_grant(
    connection: Connection, store: ObjectStore, *, secret: str, user: UserId
) -> tuple[ArtifactRecord, bytes]:
    """Consume the grant once and return verified bytes; any failure consumes nothing."""
    grant = connection.execute(
        select(
            DownloadGrant.artifact_id,
            DownloadGrant.used_at,
            (DownloadGrant.expires_at <= func.now()).label("expired"),
        ).where(
            DownloadGrant.token_hash == _hash(secret), DownloadGrant.user_id == user
        )
    ).one_or_none()
    if grant is None:
        raise GrantRejected("grant_invalid")
    if grant.used_at is not None:
        raise GrantRejected("grant_used")
    if grant.expired:
        raise GrantRejected("grant_expired")
    # The artifact must still be visible now, not only when the grant was issued.
    artifact, data = read_artifact(connection, store, grant.artifact_id)
    used = connection.execute(
        update(DownloadGrant)
        .where(
            DownloadGrant.token_hash == _hash(secret), DownloadGrant.used_at.is_(None)
        )
        .values(used_at=func.now())
    ).rowcount
    if used != 1:
        raise GrantRejected("grant_used")
    record_event(
        connection,
        org_id=artifact.org_id,
        actor=user,
        action="artifact.downloaded",
        object_type="artifact",
        object_id=artifact.id,
        reason=f"{artifact.size_bytes} bytes; sha256 {artifact.sha256}",
    )
    return artifact, data
