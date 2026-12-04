"""Rules-of-engagement input for evidence import and local analysis."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from ipaddress import ip_network
from typing import Annotated, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from packages.domain.targets import TargetKind, canonicalize_target

# Narrowest prefix accepted for a scope entry. Broader ranges are almost always a mistake.
MIN_PREFIX = {4: 8, 6: 32}

type Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
type TargetText = Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class Activity(StrEnum):
    FIXTURE_IMPORT = "fixture_import"
    EVIDENCE_IMPORT = "evidence_import"
    LOCAL_ANALYSIS = "local_analysis"
    DRAFT_REPORT = "draft_report"


class Classification(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class AiProcessing(StrEnum):
    """What the client allows a model to do with their data (P-01)."""

    NONE = "none"
    LOCAL_ONLY = "local_only"


type Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class RulesOfEngagement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorization_reference: Text
    # The signed record (P-01): who on the client side signed, and when.
    client_authorizer: Text
    authorization_signed_at: AwareDatetime
    authorization_document_sha256: Sha256Hex | None = None
    emergency_contact: Text
    starts_at: AwareDatetime
    expires_at: AwareDatetime
    targets: Annotated[list[TargetText], Field(min_length=1, max_length=100)]
    exclusions: Annotated[list[TargetText], Field(max_length=100)] = Field(
        default_factory=list
    )
    allowed_activities: Annotated[list[Activity], Field(min_length=1, max_length=4)]
    classification: Classification = Classification.CONFIDENTIAL
    ai_processing: AiProcessing = AiProcessing.LOCAL_ONLY
    retention_days: Annotated[int, Field(strict=True, ge=1, le=3650)]

    @field_validator("targets", "exclusions")
    @classmethod
    def canonical_targets(cls, values: list[str]) -> list[str]:
        return sorted({canonicalize_target(value).value for value in values})

    @field_validator("targets")
    @classmethod
    def bounded_networks(cls, values: list[str]) -> list[str]:
        for value in values:
            target = canonicalize_target(value)
            if target.kind is TargetKind.CIDR:
                network = ip_network(target.value)
                if network.prefixlen < MIN_PREFIX[network.version]:
                    raise ValueError("scope network range is too broad")
        return values

    @field_validator("allowed_activities")
    @classmethod
    def unique_activities(cls, values: list[Activity]) -> list[Activity]:
        return sorted(set(values))

    @model_validator(mode="after")
    def chronological_window(self) -> Self:
        self.starts_at = self.starts_at.astimezone(UTC)
        self.expires_at = self.expires_at.astimezone(UTC)
        self.authorization_signed_at = self.authorization_signed_at.astimezone(UTC)
        if self.expires_at <= self.starts_at:
            raise ValueError("expiry must be later than the start time")
        if self.authorization_signed_at >= self.expires_at:
            raise ValueError("the authorization must be signed before the window ends")
        if self.authorization_signed_at > datetime.now(UTC) + timedelta(minutes=5):
            raise ValueError("the authorization cannot be signed in the future")
        return self

    def snapshot(self) -> dict[str, object]:
        return {"schema_version": 1, **self.model_dump(mode="json")}

    def digest(self) -> str:
        canonical = json.dumps(self.snapshot(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
