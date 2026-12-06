"""Parser for Burp Suite issue exports (XML "Report selected issues"), M8-02.

Reads, per issue, only: Burp's serial number (the source issue ID), the host (its
IP and URL, which give the endpoint and a hostname), the issue type and name,
severity, confidence and the path when it is an ordinary route (see `_path`).
Request and response bodies, backgrounds, details and remediation
are never read, so captured credentials, cookies and tokens cannot reach the
inventory. An issue whose host has no IP address cannot be placed on an asset: it
is skipped and the import is marked incomplete, never guessed.

Exports carry an inline DTD of element and attribute declarations; the reader
accepts that for this root only and still refuses entities and external DTDs.
"""

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote, urlsplit

from apps.parser import safe_xml
from apps.parser.safe_xml import fail
from apps.parser.scanner_common import (
    MAX_RESULTS,
    address,
    finish,
    hostname,
    text,
)

FORMAT = "burp-xml"
ROOT = "issues"
FIELDS = frozenset(
    {"serialNumber", "type", "name", "host", "path", "severity", "confidence"}
)
SEVERITIES = {
    "high": "high",
    "medium": "medium",
    "low": "low",
    "information": "info",
    "info": "info",
}
CONFIDENCES = frozenset({"certain", "firm", "tentative"})
SCHEMES = {"http": 80, "https": 443}
VERSION_CHARACTERS = frozenset("0123456789.")
SSN = re.compile(r"\d{3}-\d{2}-\d{4}")
ROUTE_SEGMENT = re.compile(r"[A-Za-z0-9._~-]{1,32}")
SENSITIVE_WORDS = (
    "pass",
    "pwd",
    "token",
    "secret",
    "apikey",
    "api_key",
    "api-key",
    "session",
    "jwt",
    "bearer",
    "credential",
)


class Collector(safe_xml.Reader):
    def __init__(self) -> None:
        super().__init__()
        self.root: dict[str, str] | None = None
        self.issue: dict[str, Any] | None = None
        self.issues: list[dict[str, Any]] = []

    def wants_text(self, name: str) -> bool:
        parent = self.path[-2] if len(self.path) > 1 else None
        return parent == "issue" and name in FIELDS and self.issue is not None

    def start(self, name: str, attributes: dict[str, str]) -> None:
        parent = self.path[-2] if len(self.path) > 1 else None
        if parent is None:
            if name != ROOT or self.root is not None:
                raise fail("not_burp_xml")
            self.root = dict(attributes)
        elif name == "issue" and parent == ROOT:
            if len(self.issues) >= MAX_RESULTS:
                raise fail("too_many_results")
            self.issue = {
                "index": len(self.issues) + 1,
                "ip": None,
            }
        elif name == "host" and parent == "issue" and self.issue is not None:
            self.issue["ip"] = attributes.get("ip", "")

    def end(self, name: str, value: str | None) -> None:
        parent = self.path[-2] if len(self.path) > 1 else None
        if parent == "issue" and name in FIELDS and self.issue is not None:
            if name in self.issue:
                raise fail("duplicate_field", self._where())
            self.issue[name] = value
        elif name == "issue" and parent == ROOT and self.issue is not None:
            self.issues.append(self.issue)
            self.issue = None

    def _where(self) -> str:
        assert self.issue is not None
        return f"/{ROOT}/issue[{self.issue['index']}]"


def _version(root: dict[str, str]) -> str | None:
    value = root.get("burpVersion", "").strip()
    if not value:
        return None
    if len(value) > 32 or not set(value) <= VERSION_CHARACTERS:
        raise fail("invalid_version")
    return value


def _exported(root: dict[str, str]) -> str | None:
    """`exportTime` is Java's Date.toString(); only a UTC/GMT time is trusted."""
    value = root.get("exportTime", "").strip()
    parts = value.split()
    if len(parts) != 6 or parts[4] not in ("UTC", "GMT"):
        return None
    try:
        moment = datetime.strptime(
            " ".join(parts[:4] + parts[5:]), "%a %b %d %H:%M:%S %Y"
        )
    except ValueError:
        return None
    return moment.replace(tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _endpoint(url: str | None, where: str) -> tuple[int, str, str | None]:
    """Port, scheme and hostname from the issue's host URL."""
    if not url or len(url) > 2048:
        raise fail("invalid_host_url", where)
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise fail("invalid_host_url", where) from None
    scheme = parts.scheme.lower()
    if scheme not in SCHEMES or parts.username or parts.password:
        raise fail("invalid_host_url", where)
    return port or SCHEMES[scheme], scheme, hostname(parts.hostname)


def _path(value: str | None) -> str | None:
    """The route only, or nothing. A path can carry secrets in its segments (reset
    tokens, keys, passwords), and this isolated parser cannot run the redactor, so
    it keeps a path only when every segment is a short, ordinary route word. Anything
    else drops the whole path: losing context is safer than storing a credential."""
    if not value:
        return None
    path = unquote(value.split("?", 1)[0].split("#", 1)[0])
    if not path.startswith("/") or len(path) > 200:
        return None
    for segment in path.split("/")[1:]:
        if segment == "":
            continue
        if not ROUTE_SEGMENT.fullmatch(segment):
            return None
        lowered = segment.lower()
        if any(word in lowered for word in SENSITIVE_WORDS):
            return None
        # Long digit runs (card or account numbers) and SSN-shaped numbers are
        # personal data, not routes (re-review 2026-12-06).
        digits = segment.replace("-", "")
        if digits.isdigit() and (len(digits) >= 12 or SSN.fullmatch(segment)):
            return None
        # Long segments, or shorter runs mixing letters and digits, look like an
        # ID, key or token (AWS key IDs are 20 characters, JWTs far longer).
        if len(segment) >= 20:
            return None
        if (
            len(segment) >= 16
            and any(c.isdigit() for c in segment)
            and any(c.isalpha() for c in segment)
        ):
            return None
    return text(path)


def parse(data: bytes) -> object:
    collector = Collector()
    safe_xml.read(data, collector, "not_burp_xml", roots=(ROOT,), declarations=True)
    if collector.root is None:
        raise fail("not_burp_xml")
    version = _version(collector.root)
    observed_at = _exported(collector.root)

    hosts: dict[str, dict[str, Any]] = {}
    observations: list[dict[str, Any]] = []
    complete = True
    for issue in collector.issues:
        where = f"/{ROOT}/issue[{issue['index']}]"
        if not issue.get("ip"):
            complete = False  # Not resolved by Burp: no asset to place it on.
            continue
        asset = address(issue["ip"], where)
        port, scheme, name = _endpoint(issue.get("host"), where)
        kind = issue.get("type") or ""
        if not kind.isdigit() or len(kind) > 12:
            raise fail("invalid_issue_type", where)
        severity = SEVERITIES.get((issue.get("severity") or "").lower())
        if severity is None:
            raise fail("invalid_severity", where)
        serial = issue.get("serialNumber") or ""
        if serial and (not serial.isdigit() or len(serial) > 24):
            raise fail("invalid_serial_number", where)
        confidence = (issue.get("confidence") or "").lower()
        if confidence not in CONFIDENCES:
            raise fail("invalid_confidence", where)
        host = hosts.setdefault(
            asset,
            {
                "address": asset,
                "status": "up",
                "hostnames": [],
                "mac": None,
                "observed_at": observed_at,
                "locator": where,
            },
        )
        if name and name not in host["hostnames"]:
            host["hostnames"] = sorted([*host["hostnames"], name])
        attributes: dict[str, Any] = {
            "source": "burp",
            "issue_type": int(kind),
            "scanner_severity": severity,
            "confidence": confidence,
            "scanner_port": f"{port}/tcp",
            "cves": [],  # Burp issues name no CVEs.
        }
        if serial:
            attributes["source_issue_id"] = serial  # Burp's serial number.
        title = text(issue.get("name"))
        if title is not None:
            attributes["issue_name"] = title
        path = _path(issue.get("path"))
        if path is not None:
            attributes["path"] = path
        observations.append(
            {
                "observation_id": f"{asset}-tcp-{port}-burp-{kind}",
                "asset": asset,
                "protocol": "tcp",
                "port": port,
                "state": "open",
                "service": {"name": scheme},
                "attributes": attributes,
                "observed_at": observed_at,
                "locator": where,
            }
        )

    return finish(
        data,
        format_name=FORMAT,
        version=version,
        started_at=observed_at,
        complete=complete and bool(observations),
        hosts=list(hosts.values()),
        observations=observations,
    )
