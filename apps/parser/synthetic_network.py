"""Parser for the synthetic network summary format (fixtures/network/v1).

Strict: unknown fields, wrong types or out-of-range values reject the whole artifact.
Error messages name the rule and position only; they never echo input content.
Output is canonical, so repeated imports of the same bytes are byte-identical.
"""

import hashlib
import ipaddress
import json
import re
from datetime import UTC, datetime
from typing import Any

from apps.parser.errors import ParseError

FORMAT = "synthetic-network-summary"
MAX_OBSERVATIONS = 10_000
OBSERVATION_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
SERVICE = re.compile(r"[a-z0-9][a-z0-9_.+-]{0,63}")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
TOP_LEVEL = {"schema_version", "source", "observed_at", "observations"}
FIELDS = {
    "id",
    "asset",
    "protocol",
    "port",
    "service",
    "configuration",
    "version_label",
}
CONFIGURATION = {"legacy_tls_enabled": bool}


def _fail(rule: str, where: str = "") -> ParseError:
    return ParseError(f"{rule} at {where}" if where else rule)


def _timestamp(value: object) -> str:
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        raise _fail("invalid_observed_at")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        raise _fail("invalid_observed_at") from None
    return value


def _asset(value: object, where: str) -> str:
    if not isinstance(value, str) or len(value) > 64 or "%" in value:
        raise _fail("invalid_asset", where)
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise _fail("invalid_asset", where) from None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        raise _fail("invalid_asset", where)
    return str(address)


def _observation(raw: object, index: int, observed_at: str) -> dict[str, Any]:
    where = f"observations[{index}]"
    if not isinstance(raw, dict):
        raise _fail("invalid_observation", where)
    if set(raw) - FIELDS:
        raise _fail("unknown_field", where)
    if not FIELDS - {"configuration", "version_label"} <= set(raw):
        raise _fail("missing_field", where)

    identifier = raw["id"]
    if not isinstance(identifier, str) or not OBSERVATION_ID.fullmatch(identifier):
        raise _fail("invalid_observation_id", where)
    protocol = raw["protocol"]
    if protocol not in ("tcp", "udp"):
        raise _fail("invalid_protocol", where)
    port = raw["port"]
    if not isinstance(port, int) or isinstance(port, bool):
        raise _fail("invalid_port", where)
    if not 0 <= port <= 65535:
        raise _fail("port_out_of_range", where)
    service = raw["service"]
    if not isinstance(service, str) or not SERVICE.fullmatch(service):
        raise _fail("invalid_service", where)

    attributes: dict[str, Any] = {}
    if "configuration" in raw:
        configuration = raw["configuration"]
        if not isinstance(configuration, dict) or set(configuration) - set(
            CONFIGURATION
        ):
            raise _fail("invalid_configuration", where)
        for key, value in configuration.items():
            if type(value) is not CONFIGURATION[key]:
                raise _fail("invalid_configuration", where)
        attributes["configuration"] = dict(sorted(configuration.items()))
    if "version_label" in raw:
        label = raw["version_label"]
        if (
            not isinstance(label, str)
            or not 1 <= len(label) <= 200
            or not label.isprintable()
        ):
            raise _fail("invalid_version_label", where)
        attributes["version_label"] = label

    return {
        "observation_id": identifier,
        "asset": _asset(raw["asset"], where),
        "protocol": protocol,
        "port": port,
        "service": {"name": service},
        # The format lists services observed listening; it has no other port state.
        "state": "open",
        "observed_at": observed_at,
        "attributes": attributes,
        "locator": f"/observations/{index}",
    }


def parse(data: bytes) -> object:
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise _fail("invalid_json") from None
    if not isinstance(document, dict) or set(document) != TOP_LEVEL:
        raise _fail("invalid_document")
    if document["schema_version"] != 1 or isinstance(document["schema_version"], bool):
        raise _fail("unsupported_schema_version")
    if document["source"] != FORMAT:
        raise _fail("unsupported_source")
    observed_at = _timestamp(document["observed_at"])
    raw = document["observations"]
    if not isinstance(raw, list) or len(raw) > MAX_OBSERVATIONS:
        raise _fail("invalid_observations")

    observations = [
        _observation(item, index, observed_at) for index, item in enumerate(raw)
    ]
    identifiers = [item["observation_id"] for item in observations]
    if len(set(identifiers)) != len(identifiers):
        raise _fail("duplicate_observation_id")
    observations.sort(key=lambda item: item["observation_id"])

    body = {
        "format": FORMAT,
        "schema_version": 1,
        "observed_at": observed_at,
        "complete": True,
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "observations": observations,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return {**body, "output_sha256": hashlib.sha256(canonical.encode()).hexdigest()}
