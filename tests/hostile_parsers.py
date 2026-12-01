"""Deliberately misbehaving parsers for sandbox tests. Never registered in production."""

import socket
import sys

from apps.parser import run
from apps.parser.registry import PARSERS, ParseError, Parser


def spin(_: bytes) -> object:
    while True:
        pass


def hog(_: bytes) -> object:
    return len(bytearray(2 * 1024 * 1024 * 1024))


def crash(_: bytes) -> object:
    raise RuntimeError("boom")


def reject(_: bytes) -> object:
    raise ParseError("not the expected format")


def flood(_: bytes) -> object:
    return "x" * (4 * 1024 * 1024)


def write_file(_: bytes) -> object:
    with open("/tmp/parser-escape-test", "w") as handle:
        handle.write("escaped")
    return "wrote"


def connect(_: bytes) -> object:
    with socket.create_connection(("192.0.2.1", 80), timeout=2):
        return "connected"


def garbage(_: bytes) -> object:
    sys.stdout.write("not json")
    sys.exit(0)


for function in (spin, hog, crash, reject, flood, write_file, connect, garbage):
    PARSERS[function.__name__] = Parser(function.__name__, "test", function)

if __name__ == "__main__":
    sys.exit(run.main())
