"""Registered parsers. Each takes untrusted bytes and returns JSON-serializable data."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass


class ParseError(Exception):
    """The input is not valid for this parser. The message must not echo input content."""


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
    from apps.parser import synthetic_network

    return {
        parser.name: parser
        for parser in (
            Parser("byte_summary", "1", byte_summary),
            Parser("synthetic_network_v1", "1", synthetic_network.parse),
        )
    }


PARSERS: dict[str, Parser] = _parsers()
