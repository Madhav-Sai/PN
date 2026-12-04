from fractions import Fraction

import pytest

from packages.domain.coverage import asset_coverage, coverage


@pytest.mark.parametrize(
    ("statuses", "applicable", "assessed", "completion", "percent"),
    [
        ([], 0, 0, None, "N/A"),
        (["not_applicable"] * 3, 0, 0, None, "N/A"),
        (["pending"] * 4, 4, 0, Fraction(0), "0.0%"),
        (["pass", "fail", "pending", "blocked"], 4, 2, Fraction(1, 2), "50.0%"),
        (["pass", "partial"], 2, 1, Fraction(1, 2), "50.0%"),
        (["pass", "not_applicable", "blocked"], 2, 1, Fraction(1, 2), "50.0%"),
        (["pass"] * 2 + ["fail"], 3, 3, Fraction(1), "100.0%"),
        (["pass"] * 1999 + ["blocked"], 2000, 1999, Fraction(1999, 2000), "99.9%"),
        (["pass"] + ["pending"] * 2, 3, 1, Fraction(1, 3), "33.3%"),
        (["pass"] * 2 + ["pending"], 3, 2, Fraction(2, 3), "66.6%"),
    ],
)
def test_coverage_formula(statuses, applicable, assessed, completion, percent):
    result = coverage(statuses)
    assert (result.applicable, result.assessed, result.completion) == (
        applicable,
        assessed,
        completion,
    )
    assert result.percent == percent
    assert sum(result.by_status.values()) == len(statuses)


def test_blocked_pending_and_partial_never_count_as_done():
    for status in ("blocked", "pending", "partial"):
        result = coverage(["pass", status])
        assert result.completion == Fraction(1, 2)
        assert result.percent != "100.0%"


def test_unknown_status_is_refused():
    with pytest.raises(ValueError):
        coverage(["pass", "confirmed_by_model"])


def test_asset_coverage_is_separate_and_ignores_out_of_scope():
    result = asset_coverage({"a", "b", "c"}, {"a", "z"})
    assert (result.in_scope_assets, result.assessed_assets) == (3, 1)
    assert result.completion == Fraction(1, 3)
    assert asset_coverage(set(), {"z"}).completion is None


def test_inconclusive_and_not_assessed_never_count_as_assessed():
    """P-04: six distinct outcomes; only pass and fail are assessed, and nothing
    unknown is silently a pass."""
    from packages.domain.coverage import coverage

    result = coverage(
        [
            "pass",
            "fail",
            "partial",
            "blocked",
            "pending",
            "inconclusive",
            "not_applicable",
        ]
    )
    assert result.applicable == 6
    assert result.assessed == 2
    assert result.percent == "33.3%"
    assert set(result.by_status) >= {"inconclusive", "pending", "blocked"}
    only_unknown = coverage(["pending", "blocked", "inconclusive"])
    assert only_unknown.assessed == 0 and only_unknown.percent == "0.0%"
