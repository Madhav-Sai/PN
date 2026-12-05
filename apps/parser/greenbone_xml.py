"""Parser for Greenbone (GVM/OpenVAS) report XML, M8-01.

Accepts the XML report format as downloaded (`<report><report>…`) or a raw GMP
`<get_reports_response>`. Reads hosts (address, names, MAC, times) and one
observation per result: the endpoint plus the NVT's OID, name, family, threat,
severity, quality of detection and CVEs. Result descriptions and NVT insight text
are never read. `general/*` and `package` results go on the host's `ip/0` endpoint.
"""

import re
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
    finish,
    hostname,
    iso,
    mac,
    score,
    text,
)

FORMAT = "greenbone-xml"
OID = re.compile(r"\d{1,10}(\.\d{1,10}){3,24}")
PORT = re.compile(r"(\d{1,5})/(tcp|udp|sctp)")
HOST_LEVEL = re.compile(r"general/[A-Za-z0-9_-]{1,32}|package|")
THREATS = {
    "log": "log",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "critical": "critical",
    "false positive": "false_positive",
    "debug": "debug",
    "alarm": "alarm",
    "error": "error",
}
TEXT = frozenset(
    {
        ("gmp", "version"),
        ("scan_run_status",),
        ("scan_start",),
        ("result_count", "full"),
        ("result_count", "filtered"),
        ("host", "ip"),
        ("host", "start"),
        ("host", "end"),
        ("host", "detail", "name"),
        ("host", "detail", "value"),
        ("results", "result", "host"),
        ("results", "result", "host", "hostname"),
        ("results", "result", "port"),
        ("results", "result", "threat"),
        ("results", "result", "severity"),
        ("results", "result", "qod", "value"),
        ("results", "result", "nvt", "name"),
        ("results", "result", "nvt", "family"),
    }
)
DETAILS = frozenset({"hostname", "mac"})
ROOTS = (("report", "report"), ("get_reports_response", "report", "report"))


@dataclass
class HostEntry:
    index: int
    values: dict[str, str] = field(default_factory=dict)
    details: list[tuple[str, str]] = field(default_factory=list)
    detail: dict[str, str] = field(default_factory=dict)


class Collector(safe_xml.Reader):
    def __init__(self) -> None:
        super().__init__()
        self.base: int | None = None  # Depth of the inner <report>.
        self.root: tuple[str, ...] = ()
        self.reports = 0
        self.run: dict[str, str] = {}
        self.hosts: list[HostEntry] = []
        self.host: HostEntry | None = None
        self.results: list[dict[str, Any]] = []
        self.result: dict[str, Any] | None = None

    def _relative(self) -> tuple[str, ...] | None:
        if self.base is None or len(self.path) <= self.base:
            return None
        if tuple(self.path[: self.base]) != self.root:
            return None
        return tuple(self.path[self.base :])

    def wants_text(self, name: str) -> bool:
        relative = self._relative()
        if relative == ("host", "detail", "value"):
            # Only the details used; others (certificates, banners) can be long.
            wanted = self.host is not None and self.host.detail.get("name", "").lower()
            return wanted in DETAILS
        return relative in TEXT

    def start(self, name: str, attributes: dict[str, str]) -> None:
        if len(self.path) == 1 and name not in ("report", "get_reports_response"):
            raise fail("not_greenbone_xml")
        if tuple(self.path) in ROOTS:
            self.reports += 1
            if self.reports > 1:
                raise fail("multiple_reports")
            self.base = len(self.path)
            self.root = tuple(self.path)
            return
        relative = self._relative()
        if relative == ("host",):
            if len(self.hosts) >= MAX_HOSTS:
                raise fail("too_many_hosts")
            self.host = HostEntry(len(self.hosts) + 1)
        elif relative == ("host", "detail") and self.host is not None:
            self.host.detail = {}
        elif relative == ("results", "result"):
            if len(self.results) >= MAX_RESULTS:
                raise fail("too_many_results")
            index = len(self.results) + 1
            self.result = {
                "locator": f"/report/results/result[{index}]",
                "cve": [],
            }
        elif relative == ("results", "result", "nvt") and self.result is not None:
            self.result["oid"] = attributes.get("oid", "")
        elif (
            relative == ("results", "result", "nvt", "refs", "ref")
            and self.result is not None
            and attributes.get("type", "").lower() == "cve"
        ):
            self.result["cve"].append(attributes.get("id", ""))

    def end(self, name: str, value: str | None) -> None:
        relative = self._relative()
        if relative is None:
            return
        if relative in (("gmp", "version"), ("scan_run_status",), ("scan_start",)):
            self.run[relative[-1]] = value or ""
        elif relative in (("result_count", "full"), ("result_count", "filtered")):
            self.run[f"count_{relative[-1]}"] = value or ""
        elif relative[:1] == ("host",) and self.host is not None:
            if relative in (("host", "ip"), ("host", "start"), ("host", "end")):
                self.host.values[relative[-1]] = value or ""
            elif relative in (("host", "detail", "name"), ("host", "detail", "value")):
                self.host.detail[relative[-1]] = value or ""
            elif relative == ("host", "detail"):
                detail = self.host.detail
                if len(self.host.details) < 4096:
                    self.host.details.append(
                        (detail.get("name", ""), detail.get("value", ""))
                    )
            elif relative == ("host",):
                self.hosts.append(self.host)
                self.host = None
        elif relative[:2] == ("results", "result") and self.result is not None:
            key = {
                ("results", "result", "host"): "host",
                ("results", "result", "host", "hostname"): "hostname",
                ("results", "result", "port"): "port",
                ("results", "result", "threat"): "threat",
                ("results", "result", "severity"): "severity",
                ("results", "result", "qod", "value"): "qod",
                ("results", "result", "nvt", "name"): "name",
                ("results", "result", "nvt", "family"): "family",
            }.get(relative)
            if key is not None:
                self.result[key] = value or ""
            elif relative == ("results", "result"):
                self.results.append(self.result)
                self.result = None


def _endpoint(value: str, where: str) -> tuple[str, int, str]:
    match = PORT.fullmatch(value)
    if match:
        port = int(match.group(1))
        if not 0 < port <= 65535:
            raise fail("port_out_of_range", where)
        return match.group(2), port, f"{match.group(2)}-{port}"
    if HOST_LEVEL.fullmatch(value):
        # Host-level result on ip/0; the ID keeps GVM's own label (general/tcp...).
        label = value.replace("/", ".") or "none"
        return "ip", 0, f"ip-0-{label}"
    raise fail("invalid_port", where)


def _observation(
    result: dict[str, Any], observed: dict[str, str | None]
) -> dict[str, Any]:
    where = result["locator"]
    asset = address(result.get("host"), where)
    protocol, port, endpoint = _endpoint(result.get("port", ""), where)
    oid = result.get("oid", "")
    if not OID.fullmatch(oid) or len(oid) > 64:
        raise fail("invalid_nvt", where)
    threat = THREATS.get(result.get("threat", "").strip().lower())
    if threat is None:
        raise fail("invalid_threat", where)
    attributes: dict[str, Any] = {
        "source": "greenbone",
        "nvt_oid": oid,
        "scanner_severity": threat,
        "scanner_port": result.get("port", ""),
        "cves": cves(result["cve"], where),
    }
    for key in ("name", "family"):
        value = text(result.get(key))
        if value is not None:
            attributes[f"nvt_{key}"] = value
    severity = score(result.get("severity"), where)
    if severity is not None:
        attributes["severity_score"] = severity
    qod = result.get("qod")
    if qod:
        if not qod.isdigit() or int(qod) > 100:
            raise fail("invalid_qod", where)
        attributes["quality_of_detection"] = int(qod)
    return {
        "observation_id": f"{asset}-{endpoint}-{oid}",
        "asset": asset,
        "protocol": protocol,
        "port": port,
        "state": "open" if port else None,
        "service": {},
        "attributes": attributes,
        "observed_at": observed.get(asset),
        "locator": where,
    }


def _complete(run: dict[str, str], parsed: int) -> bool:
    """Finished, and every result is in this file: a download filtered (QoD, severity,
    rows) or paged shows fewer filtered results than full, or fewer rows than counted."""
    if run.get("scan_run_status") != "Done":
        return False
    full, filtered = run.get("count_full", ""), run.get("count_filtered", "")
    if not (full.isdigit() and filtered.isdigit()):
        return False  # Without the counts, completeness cannot be shown.
    return int(full) == int(filtered) == parsed


def parse(data: bytes) -> object:
    collector = Collector()
    safe_xml.read(
        data, collector, "not_greenbone_xml", roots=("report", "get_reports_response")
    )
    if collector.reports != 1:
        raise fail("not_greenbone_xml")
    run = collector.run
    version = run.get("version") or None
    if version is not None and not TOKEN.fullmatch(version):
        raise fail("invalid_version", "/report/gmp/version")
    started_at = iso(run.get("scan_start"), "/report/scan_start")

    entries: dict[str, dict[str, Any]] = {}
    for host in collector.hosts:
        where = f"/report/host[{host.index}]"
        asset = address(host.values.get("ip"), where)
        if asset in entries:
            raise fail("duplicate_host", where)
        names = set()
        found_mac = None
        for key, value in host.details:
            if key.lower() == "hostname":
                name = hostname(value)
                if name:
                    names.add(name)
            elif key.upper() == "MAC" and found_mac is None:
                found_mac = mac(value)
        entries[asset] = {
            "address": asset,
            "status": "up",
            "hostnames": names,
            "mac": found_mac,
            "observed_at": iso(host.values.get("start"), where) or started_at,
            "locator": where,
        }
    observed = {asset: entry["observed_at"] for asset, entry in entries.items()}
    observations = []
    for result in collector.results:
        observations.append(_observation(result, observed))
        asset = observations[-1]["asset"]
        entry = entries.setdefault(
            asset,
            {
                "address": asset,
                "status": "up",
                "hostnames": set(),
                "mac": None,
                "observed_at": started_at,
                "locator": result["locator"],
            },
        )
        name = hostname(result.get("hostname"))
        if name:
            entry["hostnames"].add(name)
        if observations[-1]["observed_at"] is None:
            observations[-1]["observed_at"] = entry["observed_at"]
    hosts = [
        {**entry, "hostnames": sorted(entry["hostnames"])} for entry in entries.values()
    ]
    return finish(
        data,
        format_name=FORMAT,
        version=version,
        started_at=started_at,
        complete=_complete(run, len(collector.results)),
        hosts=hosts,
        observations=observations,
    )
