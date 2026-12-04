import copy
from datetime import UTC, datetime, timedelta

from packages.domain.freshness import MAX_AGE_DAYS, Cited, Newer, assess
from packages.domain.report_qa import check_release
from tests.test_report_export import CONTENT, SNAPSHOT

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def cited(link, days_ago, product="Example Web", version="2.4", state="open"):
    when = None if days_ago is None else NOW - timedelta(days=days_ago)
    return Cited(link, when, state, product, version)


def newer(days_ago, product="Example Web", version="2.4", state="open"):
    when = NOW - timedelta(days=days_ago)
    return Newer("obs-new", when, when, state, product, version)


def test_undated_stale_and_drift_are_told_apart():
    facts = assess(
        [
            (cited("fresh", 1), None),
            (cited("undated", None), None),
            (cited("old", MAX_AGE_DAYS + 1), None),
            (cited("same", 10), newer(1)),  # Newer but agrees: no drift.
            (cited("changed", 10), newer(1, product="Other Proxy")),
            (cited("closed", 10), newer(1, state="closed")),
            (cited("older-newer", 1), newer(5, product="Other Proxy")),
        ],
        NOW,
    )
    assert facts["undated"] == ["undated"]
    assert facts["stale"] == ["old"]
    assert [d["link_id"] for d in facts["drift"]] == ["changed", "closed"]
    assert facts["drift"][0]["was"] == ["open", "Example Web", "2.4"]
    assert facts["drift"][0]["now"] == ["open", "Other Proxy", "2.4"]


def test_drift_after_review_blocks_release_and_staleness_warns():
    content = copy.deepcopy(CONTENT)
    finding = content["findings"][0]
    reviewed = datetime.fromisoformat(finding["review"]["reviewed_at"])
    later = (reviewed + timedelta(hours=1)).isoformat()
    finding["freshness"] = {
        "undated": [],
        "stale": ["l1"],
        "drift": [{"link_id": "l1", "recorded_at": later}],
    }
    result = check_release(content, SNAPSHOT)
    assert [i.check for i in result.blockers] == ["evidence_drift"]
    assert "stale_evidence" in [i.check for i in result.warnings]
    # Reviewed again after the newer evidence arrived: no longer blocks.
    finding["freshness"]["drift"][0]["recorded_at"] = (
        reviewed - timedelta(hours=1)
    ).isoformat()
    assert check_release(content, SNAPSHOT).passed


def test_the_report_states_freshness_problems():
    from packages.domain.report_export import render

    content = copy.deepcopy(CONTENT)
    content["findings"][0]["freshness"] = {
        "undated": ["l1"],
        "stale": [],
        "drift": [{"link_id": "l1", "recorded_at": "2026-01-01T00:00:00+00:00"}],
    }
    text = render("report.md", content, SNAPSHOT)
    assert "Evidence freshness: 1 item(s) with no stated time; 1 item(s)" in text


def test_a_far_future_claim_with_old_values_cannot_mask_drift():
    """P-05 review: every other observation counts, not just the latest claimed."""
    item = cited("cited", 10)
    genuine = newer(1, product="Other Proxy")
    masking = Newer(
        "obs-mask", NOW + timedelta(days=3650), NOW, "open", "Example Web", "2.4"
    )
    facts = assess([(item, [masking, genuine])], NOW)
    assert [d["link_id"] for d in facts["drift"]] == ["cited"]
    assert facts["drift"][0]["now"] == ["open", "Other Proxy", "2.4"]
