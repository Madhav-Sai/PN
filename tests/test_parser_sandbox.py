import hashlib
import json
import os
import time
from pathlib import Path

import pytest

from apps.parser.sandbox import Limits, Status, run_parser
from apps.parser.worker import process_one
from packages.storage.parse_jobs import ParseJobError, result, submit

FAST = Limits(seconds=3, memory_bytes=256 * 1024 * 1024, output_bytes=1024 * 1024)


def hostile(name, data=b"x", limits=FAST):
    return run_parser(name, data, limits, entry="tests.hostile_parsers")


def test_registered_parser_completes():
    outcome = run_parser("byte_summary", b"a\nb\n", FAST)
    assert outcome.status is Status.COMPLETED
    assert outcome.version == "1"
    assert outcome.output == {
        "size": 4,
        "sha256": hashlib.sha256(b"a\nb\n").hexdigest(),
        "lines": 2,
    }


def test_unknown_parser_is_refused():
    assert run_parser("../../bin/sh", b"x", FAST).status is Status.UNKNOWN_PARSER
    assert hostile("does_not_exist").status is Status.UNKNOWN_PARSER


@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("spin", Status.TIMEOUT),
        ("hog", Status.FAILED),
        ("crash", Status.FAILED),
        ("reject", Status.INVALID_INPUT),
        ("flood", Status.FAILED),
        ("write_file", Status.FAILED),
        ("garbage", Status.FAILED),
    ],
)
def test_misbehaving_parsers_never_complete(name, status):
    outcome = hostile(name)
    assert outcome.status is status
    assert outcome.output is None


def test_timeout_kills_the_child_promptly():
    started = time.monotonic()
    assert hostile("spin", limits=Limits(seconds=1)).status is Status.TIMEOUT
    assert time.monotonic() - started < 5


def test_file_writes_are_blocked():
    Path("/tmp/parser-escape-test").unlink(missing_ok=True)
    assert hostile("write_file").status is Status.FAILED
    assert not Path("/tmp/parser-escape-test").exists() or (
        Path("/tmp/parser-escape-test").stat().st_size == 0
    )


def test_invalid_input_message_is_bounded():
    outcome = hostile("reject")
    assert outcome.error == "not the expected format"


def test_worker_processes_spool_jobs_atomically(tmp_path):
    for name in ("in", "work", "out"):
        (tmp_path / name).mkdir()
    job = submit(tmp_path, "byte_summary", b"one\ntwo\n")
    assert process_one(tmp_path, FAST) == job
    assert process_one(tmp_path, FAST) is None
    done = result(tmp_path, job, timeout=1)
    assert done["status"] == "completed"
    assert done["output"]["lines"] == 2
    assert list((tmp_path / "work").iterdir()) == []
    assert list((tmp_path / "in").iterdir()) == []

    unknown = submit(tmp_path, "nope", b"x")
    process_one(tmp_path, FAST)
    assert result(tmp_path, unknown, timeout=1)["status"] == "unknown_parser"


def test_worker_ignores_incomplete_and_hostile_entries(tmp_path):
    for name in ("in", "work", "out"):
        (tmp_path / name).mkdir()
    (tmp_path / "in" / ".staging").mkdir()
    (tmp_path / "in" / "not-a-job").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, tmp_path / "in" / ("a" * 32))
    assert process_one(tmp_path, FAST) is None

    broken = tmp_path / "in" / ("b" * 32)
    broken.mkdir()
    (broken / "request.json").write_text("{not json")
    assert process_one(tmp_path, FAST) == "b" * 32
    assert (
        json.loads((tmp_path / "out" / ("b" * 32) / "result.json").read_text())[
            "status"
        ]
        == "failed"
    )

    linked = tmp_path / "in" / ("c" * 32)
    linked.mkdir()
    (linked / "request.json").write_text('{"parser": "byte_summary"}')
    secret = tmp_path / "secret"
    secret.write_text("host file")
    os.symlink(secret, linked / "input")
    assert process_one(tmp_path, FAST) == "c" * 32
    assert result(tmp_path, "c" * 32, timeout=1)["status"] == "failed"


def test_missing_result_times_out(tmp_path):
    (tmp_path / "out").mkdir()
    with pytest.raises(ParseJobError):
        result(tmp_path, "d" * 32, timeout=0.2)


def test_spool_results_are_bounded_unlinked_and_cleaned(tmp_path, monkeypatch):
    from packages.storage import parse_jobs

    for name in ("in", "work", "out"):
        (tmp_path / name).mkdir()
    job = submit(tmp_path, "byte_summary", b"x\n")
    process_one(tmp_path, FAST)
    assert result(tmp_path, job, timeout=1)["status"] == "completed"
    assert not (tmp_path / "out" / job).exists()

    big = "e" * 32
    (tmp_path / "out" / big).mkdir()
    (tmp_path / "out" / big / "result.json").write_text('{"a": "' + "x" * 100 + '"}')
    monkeypatch.setattr(parse_jobs, "MAX_RESULT_BYTES", 50)
    with pytest.raises(ParseJobError, match="too large"):
        result(tmp_path, big, timeout=1)

    linked = "f" * 32
    (tmp_path / "out" / linked).mkdir()
    secret = tmp_path / "secret.json"
    secret.write_text('{"status": "completed"}')
    os.symlink(secret, tmp_path / "out" / linked / "result.json")
    with pytest.raises(ParseJobError):
        result(tmp_path, linked, timeout=1)

    abandoned = submit(tmp_path, "byte_summary", b"evidence")
    with pytest.raises(ParseJobError):
        result(tmp_path, abandoned, timeout=0.2)
    assert not (tmp_path / "in" / abandoned).exists()


def test_uncollected_results_are_swept(tmp_path):
    from packages.storage.parse_jobs import sweep

    for name in ("in", "work", "out"):
        (tmp_path / name).mkdir()
    old = tmp_path / "out" / ("a" * 32)
    old.mkdir()
    (old / "result.json").write_text("{}")
    fresh = tmp_path / "out" / ("b" * 32)
    fresh.mkdir()
    os.utime(old, (0, 0))
    assert sweep(tmp_path, older_than=60) == 1
    assert not old.exists() and fresh.exists()


def test_worker_logs_one_json_line_per_job_without_input_or_errors(tmp_path, capsys):
    for name in ("in", "work", "out"):
        (tmp_path / name).mkdir()
    job = submit(tmp_path, "byte_summary", b"SECRET-INPUT-CANARY\n")
    process_one(tmp_path, FAST)
    bad = submit(tmp_path, "Nope Parser!", b"SECRET-INPUT-CANARY")
    process_one(tmp_path, FAST)
    lines = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert [(r["job"], r["status"], r["parser"]) for r in lines] == [
        (job, "completed", "byte_summary"),
        (bad, "unknown_parser", "invalid"),
    ]
    assert all(r["event"] == "parse.job" and r["duration_ms"] >= 0 for r in lines)
    assert "CANARY" not in json.dumps(lines)


def test_spool_entries_are_group_writable_whatever_the_umask(tmp_path):
    """Regression: under the image's umask 022 the API's job directory lost group
    write, so the parser (another user) could never rename it to claim the job, and
    every import timed out after 120 s. Results had the same problem the other way."""
    import os
    import stat

    for name in ("in", "work", "out"):
        (tmp_path / name).mkdir()
    previous = os.umask(0o077)
    try:
        job = submit(tmp_path, "byte_summary", b"x\n")
        entry = tmp_path / "in" / job
        # Group-writable, and setgid kept so files inherit the spool's group:
        # clearing it (a plain chmod 770) made the files unreadable to the parser.
        assert stat.S_IMODE(entry.stat().st_mode) == 0o2770
        for name in ("input", "request.json"):
            assert stat.S_IMODE((entry / name).stat().st_mode) == 0o640
        process_one(tmp_path, FAST)
        out = tmp_path / "out" / job
        assert stat.S_IMODE(out.stat().st_mode) == 0o2770
        assert stat.S_IMODE((out / "result.json").stat().st_mode) == 0o640
    finally:
        os.umask(previous)
    assert result(tmp_path, job, timeout=1)["status"] == "completed"
