"""Run one parser in a resource-limited child process.

This is the inner layer. The outer layer is the parser container, which has no
network interface, a read-only root, no capabilities and no host sockets.
"""

import json
import os
import resource
import subprocess
import sys
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Status(StrEnum):
    COMPLETED = "completed"
    INVALID_INPUT = "invalid_input"
    UNKNOWN_PARSER = "unknown_parser"
    TIMEOUT = "timeout"
    FAILED = "failed"


@dataclass(frozen=True)
class Limits:
    seconds: float = 30.0
    memory_bytes: int = 512 * 1024 * 1024
    output_bytes: int = 16 * 1024 * 1024


@dataclass(frozen=True)
class ParseResult:
    status: Status
    parser: str
    version: str | None = None
    output: object = None
    error: str | None = None
    details: dict[str, object] = field(default_factory=dict)


def _limit(limits: Limits) -> None:
    cpu = max(1, int(limits.seconds) + 1)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))  # No file writes at all.
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))
    os.setsid()


def run_parser(
    parser: str,
    data: bytes,
    limits: Limits = Limits(),
    *,
    entry: str = "apps.parser.run",
) -> ParseResult:
    """Never raises for bad input; a result is only COMPLETED with full, valid output.

    `entry` exists for tests that need deliberately hostile parsers; production
    callers never pass it.
    """
    try:
        process = subprocess.Popen(
            # -E ignores PYTHON* variables, -s user site-packages, -S the site module.
            [sys.executable, "-E", "-s", "-S", "-m", entry, parser],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=ROOT,
            env={"PYTHONHASHSEED": "0", "PATH": "/usr/bin:/bin"},
            preexec_fn=lambda: _limit(limits),
            close_fds=True,
        )
    except OSError:
        return ParseResult(Status.FAILED, parser, error="parser could not start")
    try:
        stdout, _ = process.communicate(data, timeout=limits.seconds)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, 9)
        process.communicate()
        return ParseResult(
            Status.TIMEOUT, parser, error="parser exceeded its time limit"
        )

    if process.returncode == 2:
        return ParseResult(Status.UNKNOWN_PARSER, parser, error="unknown parser")
    if len(stdout) > limits.output_bytes:
        return ParseResult(Status.FAILED, parser, error="parser output too large")
    try:
        body = json.loads(stdout) if stdout else None
    except ValueError:
        body = None
    if process.returncode == 3 and isinstance(body, dict):
        return ParseResult(
            Status.INVALID_INPUT, parser, error=str(body.get("error", "invalid input"))
        )
    if (
        process.returncode != 0
        or not isinstance(body, dict)
        or body.get("parser") != parser
        or "output" not in body
    ):
        return ParseResult(
            Status.FAILED,
            parser,
            error="parser failed",
            details={"exit_code": process.returncode},
        )
    return ParseResult(
        Status.COMPLETED,
        parser,
        version=str(body.get("version")),
        output=body["output"],
    )
