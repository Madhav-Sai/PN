"""Parser for Nessus v2 exports (`.nessus`, NessusClientData_v2), M8-01.

Reads hosts (address, names, MAC, scan times) and one observation per report item:
the endpoint plus the plugin's identity, severity, CVSS score and CVEs. Plugin
output, descriptions and solutions are never read. Port-0 items (host-level
results) are recorded on the host's `ip/0` endpoint.
"""

from dataclasses import dataclass, field
from typing import Any

from apps.parser import safe_xml
from apps.parser.safe_xml import fail
from apps.parser.scanner_common import (
    MAX_HOSTS,
    MAX_RESULTS,
    TOKEN,
    address,
    cves,
    epoch,
    finish,
    hostname,
    is_address,
    mac,
    score,
    text,
)

FORMAT = "nessus-v2"
ROOT = "NessusClientData_v2"
SEVERITIES = {"0": "info", "1": "low", "2": "medium", "3": "high", "4": "critical"}
ITEM_TEXT = frozenset({"risk_factor", "cvss3_base_score", "cvss_base_score", "cve"})
TAGS = frozenset(
    {
        "host-ip",
        "host-fqdn",
        "hostname",
        "mac-address",
        "HOST_START_TIMESTAMP",
        "HOST_END_TIMESTAMP",
        "HOST_END",
    }
)


@dataclass
class Host:
    index: int
    name: str
    tags: dict[str, str] = field(default_factory=dict)
    items: list[dict[str, Any]] = field(default_factory=list)


class Collector(safe_xml.Reader):
    def __init__(self) -> None:
        super().__init__()
        self.root_seen = False
        self.reports = 0
        self.hosts: list[Host] = []
        self.host: Host | None = None
        self.item: dict[str, Any] | None = None
        self.tag: str | None = None
        self.results = 0

    def _where(self) -> str:
        assert self.host is not None
        return f"/{ROOT}/Report/ReportHost[{self.host.index}]"

    def wants_text(self, name: str) -> bool:
        parent = self.path[-2] if len(self.path) > 1 else None
        if name == "tag" and parent == "HostProperties":
            return self.tag in TAGS
        return parent == "ReportItem" and name in ITEM_TEXT and self.item is not None

    def start(self, name: str, attributes: dict[str, str]) -> None:
        parent = self.path[-2] if len(self.path) > 1 else None
        if parent is None:
            if name != ROOT or self.root_seen:
                raise fail("not_nessus_v2")
            self.root_seen = True
        elif name == "Report" and parent == ROOT:
            self.reports += 1
            if self.reports > 1:
                raise fail("multiple_reports")
        elif name == "ReportHost" and parent == "Report":
            if len(self.hosts) >= MAX_HOSTS:
                raise fail("too_many_hosts")
            self.host = Host(len(self.hosts) + 1, attributes.get("name", ""))
        elif self.host is None:
            return
        elif name == "tag" and parent == "HostProperties":
            self.tag = attributes.get("name")
        elif name == "ReportItem" and parent == "ReportHost":
            self.results += 1
            if self.results > MAX_RESULTS:
                raise fail("too_many_results")
            index = len(self.host.items) + 1
            self.item = {
                "attributes": dict(attributes),
                "locator": f"{self._where()}/ReportItem[{index}]",
                "cve": [],
            }

    def end(self, name: str, value: str | None) -> None:
        parent = self.path[-2] if len(self.path) > 1 else None
        if name == "tag" and parent == "HostProperties" and self.host is not None:
            if self.tag in TAGS and value is not None:
                self.host.tags[self.tag] = value
            self.tag = None
        elif name in ITEM_TEXT and parent == "ReportItem" and self.item is not None:
            if name == "cve":
                self.item["cve"].append(value or "")
            else:
                self.item[name] = value
        elif name == "ReportItem" and self.item is not None and self.host is not None:
            self.host.items.append(self.item)
            self.item = None
        elif name == "ReportHost" and self.host is not None:
            self.hosts.append(self.host)
            self.host = None


def _endpoint(attributes: dict[str, str], where: str) -> tuple[str, int, str]:
    port = attributes.get("port", "")
    if not port.isdigit() or len(port) > 5 or int(port) > 65535:
        raise fail("port_out_of_range", where)
    protocol = attributes.get("protocol", "")
    if int(port) == 0:
        if protocol not in ("tcp", "udp", "icmp", "sctp", "ip"):
            raise fail("invalid_protocol", where)
        # Host-level result: one ip/0 endpoint per host; the ID keeps the protocol.
        return "ip", 0, f"ip-0-{protocol}"
    if protocol not in ("tcp", "udp", "sctp"):
        raise fail("invalid_protocol", where)
    return protocol, int(port), f"{protocol}-{port}"


def _observation(
    asset: str, item: dict[str, Any], observed_at: str | None
) -> dict[str, Any]:
    where = item["locator"]
    raw = item["attributes"]
    protocol, port, endpoint = _endpoint(raw, where)
    plugin = raw.get("pluginID", "")
    if not plugin.isdigit() or len(plugin) > 9:
        raise fail("invalid_plugin", where)
    severity = SEVERITIES.get(raw.get("severity", ""))
    if severity is None:
        raise fail("invalid_severity", where)
    attributes: dict[str, Any] = {
        "source": "nessus",
        "plugin_id": int(plugin),
        "scanner_severity": severity,
        "scanner_port": f"{raw.get('port')}/{raw.get('protocol')}",
        "cves": cves(item["cve"], where),
    }
    for key, source in (
        ("plugin_name", "pluginName"),
        ("plugin_family", "pluginFamily"),
    ):
        value = text(raw.get(source))
        if value is not None:
            attributes[key] = value
    risk = text(item.get("risk_factor"), 32)
    if risk is not None:
        attributes["risk_factor"] = risk
    for key in ("cvss3_base_score", "cvss_base_score"):
        value = score(item.get(key), where)
        if value is not None:
            attributes[key] = value
    service: dict[str, Any] = {}
    name = raw.get("svc_name", "").rstrip("?")
    if port and name and name != "general":
        if not TOKEN.fullmatch(name):
            raise fail("invalid_service", where)
        service["name"] = name
    return {
        "observation_id": f"{asset}-{endpoint}-{plugin}",
        "asset": asset,
        "protocol": protocol,
        "port": port,
        "state": "open" if port else None,
        "service": service,
        "attributes": attributes,
        "observed_at": observed_at,
        "locator": where,
    }


def parse(data: bytes) -> object:
    collector = Collector()
    safe_xml.read(data, collector, "not_nessus_v2", roots=("NessusClientData_v2",))
    if not collector.root_seen or collector.reports != 1:
        raise fail("not_nessus_v2")

    hosts: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    seen: set[str] = set()
    complete = bool(collector.hosts)
    for host in collector.hosts:
        where = f"/{ROOT}/Report/ReportHost[{host.index}]"
        tags = host.tags
        ip = tags.get("host-ip") or (host.name if is_address(host.name) else None)
        asset = address(ip, where)
        if asset in seen:
            raise fail("duplicate_host", where)
        seen.add(asset)
        observed_at = epoch(tags.get("HOST_START_TIMESTAMP"), where)
        ended = "HOST_END_TIMESTAMP" in tags or "HOST_END" in tags
        complete = complete and ended
        names = {
            name
            for name in (
                hostname(tags.get("host-fqdn")),
                hostname(tags.get("hostname")),
                hostname(host.name),
            )
            if name
        }
        hosts.append(
            {
                "address": asset,
                "status": "up",
                "hostnames": sorted(names),
                "mac": mac(tags.get("mac-address")),
                "observed_at": observed_at,
                "locator": where,
            }
        )
        observations += [_observation(asset, item, observed_at) for item in host.items]

    starts = sorted(h["observed_at"] for h in hosts if h["observed_at"])
    return finish(
        data,
        format_name=FORMAT,
        version=None,
        started_at=starts[0] if starts else None,
        # Complete only when every host recorded its own end.
        complete=complete,
        hosts=hosts,
        observations=observations,
    )
