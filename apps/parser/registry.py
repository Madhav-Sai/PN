"""Registered parsers. Each takes untrusted bytes and returns JSON-serializable data."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass

from apps.parser import (
    burp_xml,
    greenbone_xml,
    nessus_xml,
    nmap_xml,
    scanrunner,
    synthetic_network,
)
from apps.parser.errors import ParseError

__all__ = ["PARSERS", "ParseError", "Parser"]


@dataclass(frozen=True)
class Parser:
    name: str
    version: str
    parse: Callable[[bytes], object]


def byte_summary(data: bytes) -> object:
    """A trivial parser used to prove the isolation pipeline end to end."""
    return {
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "lines": data.count(b"\n"),
    }


def _parsers() -> dict[str, Parser]:
    return {
        parser.name: parser
        for parser in (
            Parser("byte_summary", "1", byte_summary),
            Parser("synthetic_network_v1", "1", synthetic_network.parse),
            Parser("nmap_xml", "1", nmap_xml.parse),
            Parser("scanrunner_results_v1", "1", scanrunner.parse),
            Parser("nessus_v2", "1", nessus_xml.parse),
            Parser("greenbone_xml", "1", greenbone_xml.parse),
            Parser("burp_xml", "1", burp_xml.parse),
        )
    }


PARSERS: dict[str, Parser] = _parsers()
