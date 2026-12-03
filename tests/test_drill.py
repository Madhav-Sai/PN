"""M7-07: restore drill checks that need no database."""

import copy
import hashlib

from apps.ops import drill
from packages.database.audit import GENESIS


def fingerprint():
    return {
        "tables": {"artifacts": "1:aa", "audit_events": "7:bb", "engagements": "1:cc"},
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
        "table audit_events differs": lambda f: f["tables"].update(audit_events="6:bb"),
        "table extra differs": lambda f: f["tables"].update(extra="0:"),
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
