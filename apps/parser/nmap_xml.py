"""Parser for Nmap XML output (`nmap -oX`), hardened against hostile XML.

Uses expat directly: no DTD internal subset, no external DTD, no entity
declarations, no parameter entities and no external entity resolution. Depth,
element count and attribute sizes are bounded. Errors never echo input content.
"""

import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from xml.parsers import expat

from apps.parser.errors import ParseError
from apps.parser.safe_xml import INLINE_DTD_ROOTS

FORMAT = "nmap-xml"
MAX_DEPTH = 32
MAX_ELEMENTS = 1_000_000
MAX_ATTRIBUTE = 1024
MAX_HOSTS = 65_536
PORT_STATES = frozenset(
    {"open", "closed", "filtered", "unfiltered", "open|filtered", "closed|filtered"}
)
HOST_STATES = frozenset({"up", "down", "unknown", "skipped"})
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+/-]{0,63}")
HOSTNAME = re.compile(
    r"[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)*\.?"
)
MAC = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
SERVICE_TEXT = ("product", "version", "extrainfo")


def _fail(rule: str, where: str = "") -> ParseError:
    return ParseError(f"{rule} at {where}" if where else rule)


def _epoch(value: str | None, where: str) -> str | None:
    if value is None:
        return None
    if not value.isdigit() or len(value) > 12:
        raise _fail("invalid_time", where)
    return datetime.fromtimestamp(int(value), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(value: str | None, where: str) -> str | None:
    if value is None:
        return None
    if not value.isprintable() or len(value) > 200:
        raise _fail("invalid_text", where)
    return value or None


@dataclass
class Host:
    index: int
    starttime: str | None = None
    status: str | None = None
    addresses: list[tuple[str, str]] = field(default_factory=list)
    hostnames: set[str] = field(default_factory=set)
    ports: list[dict[str, Any]] = field(default_factory=list)


class Collector:
    def __init__(self) -> None:
        self.path: list[str] = []
        self.elements = 0
        self.root_seen = False
        self.run: dict[str, str] = {}
        self.hosts: list[Host] = []
        self.host: Host | None = None
        self.port: dict[str, Any] | None = None
        self.port_index = 0
        self.finished: str | None = None

    def start(self, name: str, attributes: dict[str, str]) -> None:
        self.elements += 1
        if self.elements > MAX_ELEMENTS:
            raise _fail("too_many_elements")
        if len(self.path) >= MAX_DEPTH:
            raise _fail("too_deep")
        if any(len(value) > MAX_ATTRIBUTE for value in attributes.values()):
            raise _fail("attribute_too_long")
        parent = self.path[-1] if self.path else None
        self.path.append(name)

        if parent is None:
            if name != "nmaprun" or self.root_seen:
                raise _fail("not_nmap_xml")
            self.root_seen = True
            self.run = attributes
        elif name == "finished" and parent == "runstats":
            self.finished = attributes.get("exit", "")
        elif name == "host" and parent == "nmaprun":
            if len(self.hosts) >= MAX_HOSTS:
                raise _fail("too_many_hosts")
            self.host = Host(len(self.hosts) + 1, attributes.get("starttime"))
            self.port_index = 0
        elif self.host is not None:
            self._host_element(name, parent, attributes)

    def _host_element(self, name: str, parent: str, attributes: dict[str, str]) -> None:
        assert self.host is not None
        where = f"/nmaprun/host[{self.host.index}]"
        if name == "status" and parent == "host":
            state = attributes.get("state")
            if state not in HOST_STATES:
                raise _fail("invalid_host_status", where)
            self.host.status = state
        elif name == "address" and parent == "host":
            self.host.addresses.append(
                (attributes.get("addrtype", ""), attributes.get("addr", ""))
            )
        elif name == "hostname" and parent == "hostnames":
            hostname = attributes.get("name", "").lower()
            if not HOSTNAME.fullmatch(hostname) or len(hostname) > 253:
                raise _fail("invalid_hostname", where)
            self.host.hostnames.add(hostname.removesuffix("."))
        elif name == "port" and parent == "ports":
            self.port_index += 1
            locator = f"{where}/ports/port[{self.port_index}]"
            protocol = attributes.get("protocol")
            portid = attributes.get("portid", "")
            if protocol not in ("tcp", "udp", "sctp", "ip"):
                raise _fail("invalid_protocol", locator)
            if not portid.isdigit() or len(portid) > 5 or not 0 <= int(portid) <= 65535:
                raise _fail("port_out_of_range", locator)
            self.port = {"protocol": protocol, "port": int(portid), "locator": locator}
        elif name == "state" and parent == "port" and self.port is not None:
            state = attributes.get("state")
            if state not in PORT_STATES:
                raise _fail("invalid_port_state", self.port["locator"])
            self.port["state"] = state
            reason = attributes.get("reason")
            if reason is not None and not TOKEN.fullmatch(reason):
                raise _fail("invalid_reason", self.port["locator"])
            self.port["reason"] = reason
        elif name == "service" and parent == "port" and self.port is not None:
            locator = self.port["locator"]
            service: dict[str, Any] = {}
            for key in ("name", "tunnel", "method"):
                value = attributes.get(key)
                if value is not None:
                    if not TOKEN.fullmatch(value):
                        raise _fail("invalid_service", locator)
                    service[key] = value
            for key in SERVICE_TEXT:
                text = _text(attributes.get(key), locator)
                if text is not None:
                    service[key] = text
            confidence = attributes.get("conf")
            if confidence is not None:
                if not confidence.isdigit() or int(confidence) > 10:
                    raise _fail("invalid_service", locator)
                service["confidence"] = int(confidence)
            self.port["service"] = service

    def end(self, name: str) -> None:
        self.path.pop()
        if name == "port" and self.port is not None and self.host is not None:
            if "state" not in self.port:
                raise _fail("missing_port_state", self.port["locator"])
            self.host.ports.append(self.port)
            self.port = None
        elif name == "host" and self.host is not None:
            self.hosts.append(self.host)
            self.host = None


def _forbid(*_: object) -> None:
    raise _fail("forbidden_xml_construct")


def _no_external(*_: object) -> int:
    raise _fail("forbidden_xml_construct")


def _doctype(name: str, sysid: str | None, pubid: str | None, internal: int) -> None:
    local = sysid is None and pubid is None
    # Another supported format (Burp's inline DTD on `issues`): a format mismatch,
    # so the evidence stays quarantined for the right adapter. This runs before
    # the subset is read, so it is never parsed (review 2026-12-06).
    if local and name != "nmaprun" and name in INLINE_DTD_ROOTS:
        raise _fail("not_nmap_xml")
    if name != "nmaprun" or not local or internal:
        raise _fail("forbidden_xml_construct")


def _read(data: bytes) -> Collector:
    collector = Collector()
    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = _doctype
    parser.EntityDeclHandler = _forbid
    parser.UnparsedEntityDeclHandler = _forbid
    parser.NotationDeclHandler = _forbid
    parser.ExternalEntityRefHandler = _no_external
    parser.StartElementHandler = collector.start
    parser.EndElementHandler = collector.end
    try:
        parser.Parse(data, True)
    except expat.ExpatError:
        raise _fail("invalid_xml") from None
    if not collector.root_seen:
        raise _fail("not_nmap_xml")
    return collector


def _address(host: Host) -> tuple[str, str | None]:
    where = f"/nmaprun/host[{host.index}]"
    ips: list[str] = []
    mac = None
    for kind, value in host.addresses:
        if kind in ("ipv4", "ipv6"):
            if "%" in value:
                raise _fail("invalid_address", where)
            try:
                address = ipaddress.ip_address(value)
            except ValueError:
                raise _fail("invalid_address", where) from None
            if f"ipv{address.version}" != kind:
                raise _fail("invalid_address", where)
            # P-03: an IPv4-mapped IPv6 address is the IPv4 host, not a second one.
            mapped = getattr(address, "ipv4_mapped", None)
            ips.append(str(mapped or address))
        elif kind == "mac":
            if not MAC.fullmatch(value.lower()):
                raise _fail("invalid_address", where)
            mac = value.lower()
        else:
            raise _fail("invalid_address", where)
    if len(ips) != 1:
        raise _fail("host_needs_one_ip_address", where)
    return ips[0], mac


def parse(data: bytes) -> object:
    collector = _read(data)
    run = collector.run
    version = run.get("version")
    if run.get("scanner") != "nmap" or version is None or not TOKEN.fullmatch(version):
        raise _fail("not_nmap_xml")
    started_at = _epoch(run.get("start"), "/nmaprun")

    hosts: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    seen: set[str] = set()
    for host in collector.hosts:
        where = f"/nmaprun/host[{host.index}]"
        if host.status is None:
            raise _fail("missing_host_status", where)
        address, mac = _address(host)
        if address in seen:
            raise _fail("duplicate_host", where)
        seen.add(address)
        observed_at = _epoch(host.starttime, where) or started_at
        hosts.append(
            {
                "address": address,
                "status": host.status,
                "hostnames": sorted(host.hostnames),
                "mac": mac,
                "observed_at": observed_at,
                "locator": where,
            }
        )
        for port in host.ports:
            observations.append(
                {
                    "observation_id": f"{address}-{port['protocol']}-{port['port']}",
                    "asset": address,
                    "protocol": port["protocol"],
                    "port": port["port"],
                    "state": port["state"],
                    "reason": port.get("reason"),
                    "service": port.get("service", {}),
                    "observed_at": observed_at,
                    "locator": port["locator"],
                }
            )

    identifiers = [item["observation_id"] for item in observations]
    if len(set(identifiers)) != len(identifiers):
        raise _fail("duplicate_port")
    hosts.sort(key=lambda item: item["address"])
    observations.sort(key=lambda item: item["observation_id"])
    body = {
        "format": FORMAT,
        "schema_version": 1,
        "scanner_version": version,
        "started_at": started_at,
        # Only a scan that recorded its own successful end is complete.
        "complete": collector.finished == "success",
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "hosts": hosts,
        "observations": observations,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return {**body, "output_sha256": hashlib.sha256(canonical.encode()).hexdigest()}
