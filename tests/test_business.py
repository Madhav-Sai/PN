import pytest

from packages.domain.business import priority


@pytest.mark.parametrize(
    ("rating", "criticality", "exposure", "expected"),
    [
        ("critical", "critical", "internet", "P1"),
        ("high", "high", "internet", "P1"),
        ("high", "medium", "internal", "P2"),
        ("medium", "medium", "internal", "P3"),
        ("high", "low", "isolated", "P3"),
        ("low", "medium", "isolated", "P4"),
        ("low", "low", "isolated", "P4"),
        ("none", "critical", "internet", "P4"),
        # Missing context is visibly unknown, never a default.
        ("critical", "unknown", "internet", "unknown"),
        ("critical", "critical", "unknown", "unknown"),
        ("unscored", "critical", "internet", "unknown"),
        (None, "high", "internal", "unknown"),
    ],
)
def test_business_priority_is_a_fixed_table_over_known_inputs(
    rating, criticality, exposure, expected
):
    assert priority(rating, criticality, exposure) == expected


def test_context_never_changes_with_severity_alone():
    """The same CVSS rating can be P1 or P4: business context is separate."""
    assert priority("high", "critical", "internet") == "P1"
    assert priority("high", "low", "isolated") == "P3"


def test_the_report_keeps_business_priority_apart_and_says_when_unknown():
    import copy

    from packages.domain.report_export import render
    from tests.test_report_export import CONTENT, SNAPSHOT

    text = render("report.md", CONTENT, SNAPSHOT)
    assert "Business priority: unknown (criticality or exposure not recorded)" in text
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["business"] = {
        "criticality": "high",
        "exposure": "internet",
        "rationale": "Customer-facing payment gateway",
        "priority": "P1",
    }
    assert "Business priority: P1 (criticality high" in render(
        "report.md", content, SNAPSHOT
    )
