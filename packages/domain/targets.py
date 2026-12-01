"""Parse approved target identifiers without DNS or network access."""

import re
from dataclasses import dataclass
from enum import StrEnum
from ipaddress import IPv6Address, IPv6Network, ip_address, ip_network
from urllib.parse import urlsplit, urlunsplit

import idna

MAX_TARGET_LENGTH = 2048
MAPPED_IPV6 = IPv6Network("::ffff:0:0/96")
ESCAPE = re.compile(r"%([0-9a-fA-F]{2})")
BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")
PATH_CHARACTERS = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=:@/%-]*")
QUERY_CHARACTERS = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=:@/%?-]*")
ALTERNATE_NUMERIC_LABEL = re.compile(r"(?:[0-9]+|0x[0-9a-f]+)")


class TargetKind(StrEnum):
    IP = "ip"
    CIDR = "cidr"
    HOSTNAME = "hostname"
    URL = "url"


@dataclass(frozen=True)
class Target:
    kind: TargetKind
    value: str


def address_or_hostname(value: str) -> Target:
    if "%" in value:
        raise ValueError("zone identifiers and escaped hostnames are unsupported")
    try:
        address = ip_address(value)
    except ValueError:
        pass
    else:
        if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
            raise ValueError("use an IPv4 address for an IPv4-mapped target")
        return Target(TargetKind.IP, str(address))

    try:
        host = (
            idna.encode(value, uts46=True, std3_rules=True)
            .decode("ascii")
            .removesuffix(".")
        )
    except idna.IDNAError:
        raise ValueError("invalid target hostname") from None
    labels = host.split(".")
    if (
        len(labels) < 2
        or labels[-1].isdigit()
        or all(ALTERNATE_NUMERIC_LABEL.fullmatch(label) for label in labels)
    ):
        raise ValueError("expected an unambiguous fully qualified hostname")
    return Target(TargetKind.HOSTNAME, host)


def canonical_component(value: str, *, path: bool) -> str:
    allowed = PATH_CHARACTERS if path else QUERY_CHARACTERS
    if not allowed.fullmatch(value) or BAD_ESCAPE.search(value):
        raise ValueError("use valid percent encoding in target URL components")

    def normalize(match: re.Match[str]) -> str:
        byte = int(match[1], 16)
        if byte < 32 or byte == 127 or path and chr(byte) in "./\\%?#":
            raise ValueError("ambiguous escaped byte in target URL")
        return match[0].upper()

    return ESCAPE.sub(normalize, value)


def canonical_url(value: str) -> Target:
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError("invalid target URL authority") from None
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or "@" in parts.netloc
        or "#" in value
        or ("?" in value and not parts.query)
        or parts.netloc.endswith(":")
        or port == 0
    ):
        raise ValueError("expected an HTTP(S) URL without credentials or fragment")

    target_host = address_or_hostname(parts.hostname)
    host = target_host.value
    if parts.netloc.startswith("["):
        if target_host.kind != TargetKind.IP or ":" not in host:
            raise ValueError("expected a bracketed IPv6 address")
        suffix = parts.netloc.partition("]")[2]
        if suffix and not re.fullmatch(r":[0-9]+", suffix):
            raise ValueError("invalid IPv6 URL authority")
        host = f"[{host}]"
    elif ":" in host:
        raise ValueError("enclose a URL's IPv6 address in brackets")

    if port is not None and (parts.scheme, port) not in {("http", 80), ("https", 443)}:
        host = f"{host}:{port}"
    path = parts.path or "/"
    if "//" in path or any(part in {".", ".."} for part in path.split("/")):
        raise ValueError("ambiguous target URL path")
    path = canonical_component(path, path=True)
    query = canonical_component(parts.query, path=False)
    return Target(TargetKind.URL, urlunsplit((parts.scheme, host, path, query, "")))


def canonicalize_target(value: str) -> Target:
    if (
        not value
        or len(value) > MAX_TARGET_LENGTH
        or "\\" in value
        or any(
            character.isspace() or ord(character) < 32 or ord(character) == 127
            for character in value
        )
    ):
        raise ValueError("invalid target identifier")

    if "://" in value:
        return canonical_url(value)
    if "/" in value:
        address, _, prefix = value.partition("/")
        if "%" in address or not re.fullmatch(r"(?:0|[1-9][0-9]*)", prefix):
            raise ValueError("use a CIDR prefix length")
        network = ip_network(value, strict=True)
        if isinstance(network, IPv6Network) and network.subnet_of(MAPPED_IPV6):
            raise ValueError("use an IPv4 network for an IPv4-mapped target")
        return Target(TargetKind.CIDR, str(network))
    return address_or_hostname(value)
