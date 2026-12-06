"""A queued background import that never finished reads as interrupted."""

from datetime import UTC, datetime, timedelta

from apps.api.artifacts import QUEUED_FOR, _presented


def test_recent_queue_stays_queued_and_old_one_reads_interrupted() -> None:
    now = datetime.now(UTC)
    fresh = {"adapter": "nmap_xml", "outcome": "queued", "detail": None, "at": now}
    assert _presented(fresh) == fresh
    stale = {**fresh, "at": now - QUEUED_FOR - timedelta(seconds=1)}
    shown = _presented(stale)
    assert shown is not None
    assert shown["outcome"] == "interrupted"
    assert "import it again" in shown["detail"]
    done = {**stale, "outcome": "completed"}
    assert _presented(done) == done
    assert _presented(None) is None
