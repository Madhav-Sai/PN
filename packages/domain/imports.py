"""The contract every evidence import adapter satisfies.

An adapter pairs an isolated parser with the media types it accepts and its
verification status. Parser output is untrusted until it validates against
ParsedImport here; only validated output reaches normalization and storage.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from ipaddress import ip_address
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

type Token = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.+/|:-]{0,127}$")
]
type Text = Annotated[str, StringConstraints(max_length=200)]
type Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
type Timestamp = Annotated[
    str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
]


class AdapterStatus(StrEnum):
    ENABLED = "enabled"
    BLOCKED = "blocked"  # Real output not inspected; import refused.


@dataclass(frozen=True)
class Adapter:
    name: str
    parser: str
    media_types: frozenset[str]
    status: AdapterStatus
    verified_against: str
    notes: str = ""


ADAPTERS: Mapping[str, Adapter] = MappingProxyType(
    {
        adapter.name: adapter
        for adapter in (
            Adapter(
                "synthetic_network_v1",
                "synthetic_network_v1",
                frozenset({"application/json"}),
                AdapterStatus.ENABLED,
                "fixtures/network/v1 (synthetic)",
            ),
            Adapter(
                "nmap_xml",
                "nmap_xml",
                frozenset({"application/xml", "text/xml"}),
                AdapterStatus.ENABLED,
                "fixtures/nmap/v1 (synthetic nmap 7.95 -oX output)",
                "Ports, services and hosts only; OS, NSE and traceroute data ignored.",
            ),
            Adapter(
                "scanrunner",
                "scanrunner_results_v1",
                frozenset({"application/zip"}),
                AdapterStatus.ENABLED,
                "ScanRunner 1.7.3 (commit 6df066e); fixtures/scanrunner/1.7.3 (synthetic)",
                "Zipped results folder: per-target Nmap XML plus outcome logs. "
                "NetExec tables and inventories are ignored; see "
                "docs/integrations/scanrunner.md.",
            ),
            Adapter(
                "nessus_v2",
                "nessus_v2",
                frozenset({"application/xml", "text/xml"}),
                AdapterStatus.ENABLED,
                "fixtures/nessus/v1 (synthetic NessusClientData_v2 export)",
                "Hosts and one observation per report item with plugin, severity, "
                "CVSS and CVEs. Plugin output, descriptions and solutions are not "
                "read. Not yet checked against a real Nessus export; see "
                "docs/integrations/scanner-reports.md.",
            ),
            Adapter(
                "greenbone_xml",
                "greenbone_xml",
                frozenset({"application/xml", "text/xml"}),
                AdapterStatus.ENABLED,
                "fixtures/greenbone/v1 (synthetic GVM 22.4 report XML)",
                "Hosts and one observation per result with NVT, threat, severity, "
                "QoD and CVEs. Descriptions are not read. Not yet checked against a "
                "real Greenbone export; see docs/integrations/scanner-reports.md.",
            ),
            Adapter(
                "burp_xml",
                "burp_xml",
                frozenset({"application/xml", "text/xml"}),
                AdapterStatus.ENABLED,
                "fixtures/burp/v1 (synthetic Burp Suite issues export)",
                "One observation per issue with type, name, severity, confidence "
                "and path (query removed) on the host's IP and port. Requests, "
                "responses and issue text are not read; issues without an IP are "
                "skipped and the import is marked incomplete. Not yet checked "
                "against a real Burp export; see docs/integrations/scanner-reports.md.",
            ),
        )
    }
)


class AdapterUnavailable(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def adapter_for(name: str, media_type: str) -> Adapter:
    adapter = ADAPTERS.get(name)
    if adapter is None:
        raise AdapterUnavailable("unknown_adapter")
    if adapter.status is not AdapterStatus.ENABLED:
        raise AdapterUnavailable("adapter_blocked")
    if media_type not in adapter.media_types:
        raise AdapterUnavailable("media_type_not_accepted")
    return adapter


class Observation(BaseModel):
    """One normalized network observation, common to every adapter."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    observation_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    asset: str
    protocol: Literal["tcp", "udp", "sctp", "ip"]
    port: Annotated[int, Field(strict=True, ge=0, le=65535)]
    state: Token | None = None
    service: dict[str, str | int | bool] | None = None
    attributes: dict[str, object] | None = None
    observed_at: Timestamp | None
    locator: Annotated[str, StringConstraints(min_length=1, max_length=256)]

    @field_validator("asset")
    @classmethod
    def canonical_ip(cls, value: str) -> str:
        if "%" in value:
            raise ValueError("zone identifiers are not allowed")
        address = ip_address(value)
        if str(address) != value:
            raise ValueError("asset must be a canonical IP address")
        return value


class ParsedImport(BaseModel):
    """Validated parser output. Rejects anything the contract does not describe."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    format: Token
    schema_version: Literal[1]
    complete: Annotated[bool, Field(strict=True)]
    input_sha256: Sha256
    output_sha256: Sha256
    observations: Annotated[list[Observation], Field(max_length=1_000_000)]
    hosts: list[dict[str, object]] = Field(default_factory=list, max_length=65_536)

    @field_validator("observations")
    @classmethod
    def unique(cls, values: list[Observation]) -> list[Observation]:
        identifiers = [value.observation_id for value in values]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("duplicate observation_id")
        return values
