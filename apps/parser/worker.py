"""Process parse jobs from a spool directory shared with the API.

Layout (all under one root):
    in/<job>/request.json, in/<job>/input   written by the API, then renamed into in/
    work/<job>/                             claimed by an atomic rename
    out/<job>/result.json                   published by an atomic rename
The worker needs no network and no database.
"""

import argparse
import json
import os
import re
import secrets
import shutil
import sys
import time
from dataclasses import asdict
from pathlib import Path

from apps.parser.sandbox import Limits, ParseResult, Status, run_parser

JOB = re.compile(r"[0-9a-f]{32}")
MAX_INPUT = int(os.environ.get("PARSER_MAX_INPUT_BYTES", str(64 * 1024 * 1024)))


def _publish(spool: Path, job: str, result: ParseResult) -> None:
    staging = spool / "out" / f".{job}-{secrets.token_hex(8)}"
    staging.mkdir(mode=0o770)
    (staging / "result.json").write_text(json.dumps(asdict(result)), encoding="utf-8")
    os.rename(staging, spool / "out" / job)


def process_one(spool: Path, limits: Limits = Limits()) -> str | None:
    """Claim and process the oldest waiting job. Returns its ID, or None if idle."""
    for entry in sorted((spool / "in").iterdir(), key=lambda p: p.stat().st_mtime):
        if not JOB.fullmatch(entry.name) or entry.is_symlink() or not entry.is_dir():
            continue
        work = spool / "work" / entry.name
        try:
            os.rename(entry, work)
        except OSError:
            continue  # Another worker claimed it.
        try:
            request = json.loads((work / "request.json").read_text(encoding="utf-8"))
            parser = str(request["parser"])
            source = work / "input"
            if source.is_symlink() or source.stat().st_size > MAX_INPUT:
                result = ParseResult(Status.FAILED, parser, error="input rejected")
            else:
                result = run_parser(parser, source.read_bytes(), limits)
        except (OSError, ValueError, KeyError, TypeError):
            result = ParseResult(Status.FAILED, "unknown", error="malformed job")
        _publish(spool, entry.name, result)
        shutil.rmtree(work, ignore_errors=True)
        return entry.name
    return None


def main(argv: list[str] | None = None) -> int:
    options = argparse.ArgumentParser(prog="python -m apps.parser.worker")
    options.add_argument("--spool", type=Path, default=Path("/spool"))
    options.add_argument("--once", action="store_true")
    args = options.parse_args(argv)
    for name in ("in", "work", "out"):
        (args.spool / name).mkdir(mode=0o770, exist_ok=True)
    while True:
        handled = process_one(args.spool)
        if args.once:
            return 0
        if handled is None:
            time.sleep(0.5)


if __name__ == "__main__":
    sys.exit(main())
