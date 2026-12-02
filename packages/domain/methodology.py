"""Versioned methodology catalogs and deterministic check applicability.

A catalog is code-reviewed data pinned by SHA-256. Applicability is decided by
fixed rules over normalized observations; a model never decides it.
"""

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ROOT = Path(__file__).resolve().parents[2] / "methodologies"

type CheckId = Annotated[
    str, StringConstraints(pattern=r"^[A-Z]{2,8}-[A-Z]{2,8}-\d{3}$")
]
type SemVer = Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+$")]
type Line = Annotated[str, StringConstraints(min_length=1, max_length=300)]


class EvidenceKind(StrEnum):
    INVENTORY_OBSERVATION = "inventory_observation"
    SERVICE_OBSERVATION = "service_observation"
    VERSION_OBSERVATION = "version_observation"
    CONFIGURATION_OBSERVATION = "configuration_observation"
    SEGMENTATION_EVIDENCE = "segmentation_evidence"
    ANALYST_NOTE = "analyst_note"


class Applicability(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    level: Literal["engagement", "asset", "service"]
    states: tuple[str, ...] = ()
    service_names: tuple[str, ...] = ()
    ports: tuple[Annotated[int, Field(strict=True, ge=0, le=65535)], ...] = ()
    tunnels: tuple[str, ...] = ()
    has_version: bool = False
    without_tunnel: bool = False

    @model_validator(mode="after")
    def service_rules_need_service_level(self) -> "Applicability":
        service_rules = (
            self.states
            or self.service_names
            or self.ports
            or self.tunnels
            or self.has_version
            or self.without_tunnel
        )
        if service_rules and self.level != "service":
            raise ValueError("service rules require level 'service'")
        return self


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: CheckId
    version: SemVer
    category: Annotated[str, StringConstraints(pattern=r"^[a-z_]{3,40}$")]
    title: Line
    objective: Line
    applicability: Applicability
    required_evidence: Annotated[tuple[EvidenceKind, ...], Field(min_length=1)]
    limitations: Line


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{3,64}$")]
    version: SemVer
    title: Line
    source: Line
    license: Line
    checks: Annotated[tuple[Check, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_ids(self) -> "Catalog":
        ids = [check.id for check in self.checks]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate check id")
        return self

    def check(self, check_id: str) -> Check:
        for check in self.checks:
            if check.id == check_id:
                return check
        raise KeyError(check_id)


@dataclass(frozen=True)
class LoadedCatalog:
    catalog: Catalog
    sha256: str
    path: str


class CatalogIntegrityError(Exception):
    """The catalog bytes do not match the pinned hash."""


def load_catalog(
    relative: str = "network-review/1.0.0.json", root: Path = ROOT
) -> LoadedCatalog:
    data = (root / relative).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    pins: dict[str, str] = {}
    for line in (root / "SHA256SUMS").read_text("ascii").splitlines():
        pinned, _, path = line.partition("  ")
        pins[path] = pinned
    if pins.get(relative) != digest:
        raise CatalogIntegrityError(f"{relative} does not match SHA256SUMS")
    return LoadedCatalog(Catalog.model_validate(json.loads(data)), digest, relative)


@dataclass(frozen=True)
class ServiceFacts:
    protocol: str
    port: int
    state: str | None
    name: str | None
    tunnel: str | None
    has_version: bool


def applies_to_service(applicability: Applicability, service: ServiceFacts) -> bool:
    if applicability.level != "service":
        return False
    if applicability.states and service.state not in applicability.states:
        return False
    selectors = (
        applicability.service_names or applicability.ports or applicability.tunnels
    )
    if selectors and not (
        service.name in applicability.service_names
        or service.port in applicability.ports
        or (service.tunnel is not None and service.tunnel in applicability.tunnels)
    ):
        return False
    if applicability.has_version and not service.has_version:
        return False
    if applicability.without_tunnel and service.tunnel is not None:
        return False
    return True


@dataclass(frozen=True)
class AssetFacts:
    asset: str
    services: tuple[ServiceFacts, ...]


@dataclass(frozen=True)
class PlannedCheck:
    check_id: str
    asset: str | None
    protocol: str | None
    port: int | None


def plan(catalog: Catalog, assets: list[AssetFacts]) -> list[PlannedCheck]:
    """Every applicable (check, target) pair, sorted, from the same inputs every time."""
    planned: set[PlannedCheck] = set()
    for check in catalog.checks:
        rule = check.applicability
        if rule.level == "engagement":
            planned.add(PlannedCheck(check.id, None, None, None))
        for asset in assets:
            if rule.level == "asset":
                planned.add(PlannedCheck(check.id, asset.asset, None, None))
            for service in asset.services:
                if applies_to_service(rule, service):
                    planned.add(
                        PlannedCheck(
                            check.id, asset.asset, service.protocol, service.port
                        )
                    )
    return sorted(
        planned,
        key=lambda p: (p.check_id, p.asset or "", p.protocol or "", p.port or -1),
    )


ANALYST_SUPPLIED = frozenset(
    {EvidenceKind.SEGMENTATION_EVIDENCE, EvidenceKind.ANALYST_NOTE}
)


def review_task_type(check: Check) -> str:
    """The registered review task for a check, decided by its evidence, never a model."""
    needed = set(check.required_evidence)
    if EvidenceKind.VERSION_OBSERVATION in needed:
        return "review_advisory_applicability"
    if EvidenceKind.CONFIGURATION_OBSERVATION in needed:
        return "review_configuration_evidence"
    if needed <= ANALYST_SUPPLIED:
        return "request_analyst_evidence"
    return "review_inventory"
