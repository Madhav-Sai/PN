"""Hand evidence to the isolated parser worker through the shared spool."""

import json
import os
import secrets
import time
from collections.abc import Callable
from pathlib import Path


class ParseJobError(Exception):
    """The job could not be submitted or its result could not be read."""


def submit(spool: Path, parser: str, data: bytes) -> str:
    job = secrets.token_hex(16)
    staging = spool / "in" / f".{job}"
    staging.mkdir(mode=0o770)
    (staging / "input").write_bytes(data)
    (staging / "request.json").write_text(json.dumps({"parser": parser}), "utf-8")
    os.rename(staging, spool / "in" / job)  # The worker only sees complete jobs.
    return job


def result(
    spool: Path, job: str, *, timeout: float, poll: float = 0.1
) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    path = spool / "out" / job / "result.json"
    while time.monotonic() < deadline:
        if path.exists():
            data = json.loads(path.read_text("utf-8"))
            if not isinstance(data, dict):
                raise ParseJobError("malformed parser result")
            return data
        time.sleep(poll)
    raise ParseJobError("parser result not available in time")


def spool_runner(
    spool: Path, timeout: float
) -> Callable[[str, bytes], dict[str, object]]:
    """A parse runner backed by the isolated worker. Raises ParseJobError if unavailable."""

    def run(parser: str, data: bytes) -> dict[str, object]:
        return result(spool, submit(spool, parser, data), timeout=timeout)

    return run
