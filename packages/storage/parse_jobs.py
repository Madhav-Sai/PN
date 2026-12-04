"""Hand evidence to the isolated parser worker through the shared spool."""

import json
import os
import secrets
import shutil
import time
from collections.abc import Callable
from pathlib import Path

MAX_RESULT_BYTES = 64 * 1024 * 1024


class ParseJobError(Exception):
    """The job could not be submitted or its result could not be read."""


def _write_private(path: Path, content: bytes) -> None:
    """Create the file 0640 and set it again while still empty, so its content is
    never readable by others whatever the umask."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
    with os.fdopen(descriptor, "wb") as handle:
        os.fchmod(handle.fileno(), 0o640)
        handle.write(content)


def submit(spool: Path, parser: str, data: bytes) -> str:
    job = secrets.token_hex(16)
    staging = spool / "in" / f".{job}"
    staging.mkdir()
    # The parser runs as another user in the shared spool group. It claims a job by
    # renaming its directory, which needs write permission on the directory itself,
    # and reads the files. Set modes explicitly: the process umask (022 in the image)
    # would otherwise strip group write and the job would never be picked up.
    os.chmod(staging, 0o2770)  # Keep setgid: files inherit the shared spool group.
    for name, content in (
        ("input", data),
        ("request.json", json.dumps({"parser": parser}).encode("utf-8")),
    ):
        _write_private(staging / name, content)
    os.rename(staging, spool / "in" / job)  # The worker only sees complete jobs.
    return job


def result(
    spool: Path, job: str, *, timeout: float, poll: float = 0.1
) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    directory = spool / "out" / job
    path = directory / "result.json"
    while time.monotonic() < deadline:
        if path.exists():
            try:
                descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(descriptor, "rb") as handle:
                    raw = handle.read(MAX_RESULT_BYTES + 1)
                if len(raw) > MAX_RESULT_BYTES:
                    raise ParseJobError("parser result too large")
                data = json.loads(raw)
            except (OSError, ValueError):
                raise ParseJobError("malformed parser result") from None
            finally:
                # Parsed evidence must not linger in the spool outside retention.
                if not directory.is_symlink():
                    shutil.rmtree(directory, ignore_errors=True)
            if not isinstance(data, dict):
                raise ParseJobError("malformed parser result")
            return data
        time.sleep(poll)
    # Do not leave unclaimed evidence behind after giving up.
    shutil.rmtree(spool / "in" / job, ignore_errors=True)
    raise ParseJobError("parser result not available in time")


def sweep(spool: Path, *, older_than: float = 600.0) -> int:
    """Delete results nobody collected (for example after a caller timed out)."""
    removed = 0
    cutoff = time.time() - older_than
    for entry in (spool / "out").iterdir():
        try:
            stale = entry.lstat().st_mtime < cutoff
        except OSError:
            continue
        if stale:
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
            removed += 1
    return removed


def spool_runner(
    spool: Path, timeout: float
) -> Callable[[str, bytes], dict[str, object]]:
    """A parse runner backed by the isolated worker. Raises ParseJobError if unavailable."""

    def run(parser: str, data: bytes) -> dict[str, object]:
        sweep(spool)
        return result(spool, submit(spool, parser, data), timeout=timeout)

    return run
