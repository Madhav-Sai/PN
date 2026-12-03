"""M7-07: restore drill checks that need no database."""

import copy
import hashlib
import subprocess
import sys

import pytest

from apps.ops import drill
from packages.database.audit import GENESIS


def fingerprint():
    return {
        "version": drill.FINGERPRINT_VERSION,
        "schema_version": ["synthetic_revision"],
        "tables": {
            "sentinel.artifacts": "1:aa",
            "sentinel.audit_events": "7:bb",
            "sentinel.engagements": "1:cc",
            "sentinel_graph.checkpoints": "4:dd",
        },
        "global_stop": [False],
        "engagement_stops": {"e1": True},
        "audit": {"org": 0},
        "artifacts": [["org/obj", "f" * 64, 3]],
    }


def test_the_drill_uses_the_applications_audit_genesis():
    assert drill.GENESIS == GENESIS


def test_an_identical_restore_has_no_problems():
    assert drill.compare(fingerprint(), fingerprint()) == []


def test_every_kind_of_difference_is_reported():
    before = fingerprint()
    cases = {
        "table sentinel.audit_events differs": lambda f: f["tables"].update(
            {"sentinel.audit_events": "6:bb"}
        ),
        "table sentinel_graph.checkpoints differs": lambda f: f["tables"].pop(
            "sentinel_graph.checkpoints"
        ),
        "table sentinel.extra differs": lambda f: f["tables"].update(
            {"sentinel.extra": "0:"}
        ),
        "schema_version differs": lambda f: f.update(schema_version=["other_revision"]),
        "global_stop differs": lambda f: f.update(global_stop=[True]),
        "engagement_stops differs": lambda f: f["engagement_stops"].update(e1=False),
        "artifacts differs": lambda f: f.update(artifacts=[]),
        "audit chain broken for 1 organization(s)": lambda f: f["audit"].update(org=2),
        "audit chains missing or added": lambda f: f["audit"].update(other=0),
    }
    for problem, change in cases.items():
        after = copy.deepcopy(before)
        change(after)
        assert problem in drill.compare(before, after), problem


def test_objects_must_exist_and_match_their_recorded_hash_and_size(tmp_path):
    data = b"abc"
    digest = hashlib.sha256(data).hexdigest()
    (tmp_path / "org").mkdir()
    (tmp_path / "org" / "good").write_bytes(data)
    (tmp_path / "org" / "bad").write_bytes(b"abd")
    rows = [["org/good", digest, 3], ["org/bad", digest, 3], ["org/gone", digest, 3]]
    problems = drill.check_objects(tmp_path, rows)
    assert problems == [
        f"object does not match its record ({digest[:12]})",
        f"object missing for an artifact ({digest[:12]})",
    ]
    assert drill.check_objects(tmp_path, rows[:1]) == []


@pytest.mark.parametrize(
    "override",
    ["-f compose.yaml -p production", "-f compose.yaml -f compose.prod.yaml"],
)
def test_drill_refuses_compose_overrides_before_running_commands(monkeypatch, override):
    monkeypatch.setenv("PN_COMPOSE_FILES", override)
    with pytest.raises(drill.DrillError, match="repository compose.yaml only"):
        drill.crash()


def test_drill_compose_is_separate_from_the_source_project(monkeypatch):
    monkeypatch.delenv("PN_COMPOSE_FILES", raising=False)
    monkeypatch.setenv("PN_COMPOSE", "-p synthetic-source -f compose.yaml")
    assert drill.compose()[2:4] == ["-p", "synthetic-source"]
    assert drill.drill_compose()[2:] == [
        "-p",
        "pn-sentinel-drill",
        "-f",
        str(drill.ROOT / "compose.yaml"),
    ]


def test_restore_refuses_old_fingerprints_before_opening_backup(tmp_path):
    outdated = fingerprint()
    del outdated["version"]
    with pytest.raises(drill.DrillError, match="take a new source fingerprint"):
        drill.restore(tmp_path / "missing", tmp_path / "identity", outdated, False)


@pytest.mark.parametrize(
    "script, message",
    [
        ("raise SystemExit(1)", "exited before enough writes"),
        ("import time; time.sleep(5)", "timed out waiting"),
    ],
)
def test_inconclusive_crash_does_not_kill_or_restart_database(
    monkeypatch, script, message
):
    actual_popen = subprocess.Popen
    commands = []

    def record_run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, b"synthetic-db\n")

    def start_writer(command, **kwargs):
        return actual_popen([sys.executable, "-c", script], **kwargs)

    monkeypatch.setattr(drill, "fingerprint", lambda base: fingerprint())
    monkeypatch.setattr(drill, "psql", lambda base, sql: "")
    monkeypatch.setattr(drill, "run", record_run)
    monkeypatch.setattr(drill.subprocess, "Popen", start_writer)
    monkeypatch.setattr(drill, "CRASH_ACK_TIMEOUT", 0.4)
    with pytest.raises(drill.DrillError, match=message):
        drill.crash(writes=10)
    assert [command[-3:] for command in commands] == [["ps", "-q", "db"]]


def test_wait_for_writes_counts_complete_acknowledgements():
    script = "import time; print('INSERT 0 1\\nother\\nINSERT 0 1', flush=True); time.sleep(5)"
    with subprocess.Popen(
        [sys.executable, "-c", script], stdout=subprocess.PIPE
    ) as writer:
        try:
            assert drill._wait_for_writes(writer, 2) == 2
        finally:
            writer.kill()
