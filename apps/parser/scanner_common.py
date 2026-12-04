"""Validation shared by the Nessus and Greenbone parsers (M8-01).

Scanner claims (plugin, severity, CVEs) become observation attributes: evidence a
person reviews, never findings by themselves. Free text the scanner copies from the
target (plugin output, descriptions, solutions) is not read at all, so a secret in
it cannot reach the inventory.
"""

import hashlib
import ipaddress
import json
import re
from datetime import UTC, datetime
from typing import Any

from apps.parser.safe_xml import fail

TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+/-]{0,63}")
HOSTNAME = re.compile(
    r"[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)*\.?"
)
MAC = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
CVE = re.compile(r"CVE-\d{4}-\d{4,7}")
SCORE = re.compile(r"-?\d{1,2}(\.\d{1,2})?")
MAX_HOSTS = 65_536
MAX_RESULTS = 1_000_000
MAX_CVES = 64


def address(value: str | None, where: str) -> str:
    if not value or "%" in value:
        raise fail("invalid_address", where)
    try:
        parsed = ipaddress.ip_address(value)
    except ValueError:
        raise fail("invalid_address", where) from None
    # P-03: an IPv4-mapped IPv6 address is the IPv4 host, not a second identity.
    mapped = getattr(parsed, "ipv4_mapped", None)
    return str(mapped or parsed)


def is_address(value: str | None) -> bool:
    try:
        address(value, "")
    except Exception:
        return False
    return True


def hostname(value: str | None) -> str | None:
    """A usable DNS name, or None. A bad name only loses an alias, never the import."""
    if not value:
        return None
    name = value.strip().lower()
    if len(name) > 253 or not HOSTNAME.fullmatch(name) or is_address(name):
        return None
    return name.removesuffix(".")


def mac(value: str | None) -> str | None:
    for candidate in (value or "").replace(",", "\n").split():
        candidate = candidate.strip().lower().replace("-", ":")
        if MAC.fullmatch(candidate):
            return candidate
    return None


def text(value: str | None, limit: int = 200) -> str | None:
    """Printable, single-line, bounded. Longer names are cut, not refused."""
    if value is None:
        return None
    value = " ".join(value.split())
    if not value:
        return None
    if not value.isprintable():
        return None
    return value if len(value) <= limit else value[: limit - 1] + "…"


def score(value: str | None, where: str) -> str | None:
    if value is None or value == "":
        return None
    if not SCORE.fullmatch(value) or not -1 <= float(value) <= 10:
        raise fail("invalid_score", where)
    return value


def cves(values: list[str], where: str) -> list[str]:
    found: set[str] = set()
    for value in values:
        for item in value.replace(",", " ").split():
            if not CVE.fullmatch(item):
                raise fail("invalid_cve", where)
            found.add(item)
    if len(found) > MAX_CVES:
        raise fail("too_many_cves", where)
    return sorted(found)


def epoch(value: str | None, where: str) -> str | None:
    if value is None or value == "":
        return None
    if not value.isdigit() or len(value) > 12:
        raise fail("invalid_time", where)
    return datetime.fromtimestamp(int(value), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso(value: str | None, where: str) -> str | None:
    if value is None or value == "":
        return None
    if len(value) > 40:
        raise fail("invalid_time", where)
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise fail("invalid_time", where) from None
    if moment.tzinfo is None:
        raise fail("invalid_time", where)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def finish(
    data: bytes,
    *,
    format_name: str,
    version: str | None,
    started_at: str | None,
    complete: bool,
    hosts: list[dict[str, Any]],
    observations: list[dict[str, Any]],
) -> dict[str, Any]:
    # Scanners repeat a check on one endpoint (GVM emits several results per NVT).
    # Repeats keep document order and get an ordinal, so no result is dropped and
    # the same report always yields the same IDs.
    seen: dict[str, int] = {}
    for item in observations:
        base = item["observation_id"]
        seen[base] = seen.get(base, 0) + 1
        if seen[base] > 1:
            item["observation_id"] = f"{base}~{seen[base]}"
    hosts.sort(
        key=lambda item: (
            ipaddress.ip_address(item["address"]).version,
            item["address"],
        )
    )
    observations.sort(key=lambda item: item["observation_id"])
    body = {
        "format": format_name,
        "schema_version": 1,
        "scanner_version": version,
        "started_at": started_at,
        "complete": complete,
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "hosts": hosts,
        "observations": observations,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return {**body, "output_sha256": hashlib.sha256(canonical.encode()).hexdigest()}
