from decimal import Decimal

import pytest

from packages.domain.cvss import base_score, roundup

# Reference base scores as published by NVD/FIRST for these well-known vectors.
REFERENCE = [
    ("AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", "9.8", "critical"),
    ("AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H", "10.0", "critical"),
    ("AV:N/AC:L/PR:N/UI:R/S:C/C:L/I:L/A:N", "6.1", "medium"),
    ("AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N", "5.9", "medium"),
    ("AV:L/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", "7.8", "high"),
    ("AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", "8.8", "high"),
    ("AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N", "7.5", "high"),
    ("AV:N/AC:L/PR:H/UI:N/S:C/C:H/I:H/A:H", "9.1", "critical"),
    ("AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N", "5.3", "medium"),
    ("AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H", "7.5", "high"),
    ("AV:P/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N", "1.6", "low"),
    ("AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:N", "0.0", "none"),
    ("AV:A/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", "8.8", "high"),
    ("AV:N/AC:L/PR:L/UI:N/S:C/C:L/I:L/A:N", "6.4", "medium"),
]


@pytest.mark.parametrize(("metrics", "score", "rating"), REFERENCE)
def test_reference_vectors_match_published_scores(metrics, score, rating):
    result = base_score("CVSS:3.1/" + metrics)
    assert result is not None
    assert result.score == Decimal(score)
    assert result.severity == rating
    assert result.version == "3.1"


@pytest.mark.parametrize(
    "vector",
    [
        None,
        "",
        "AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",  # No version prefix.
        "CVSS:3.0/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",  # Unsupported version.
        "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N",
        "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H",  # Missing A.
        "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:X",  # Not defined is not a base value.
        "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H/E:P",  # Temporal metric.
        "CVSS:3.1/AC:L/AV:N/PR:N/UI:N/S:U/C:H/I:H/A:H",  # Out of order.
        "CVSS:3.1/AV:N/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
        "CVSS:3.1/AV:Q/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
        "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:Z/C:H/I:H/A:H",
    ],
)
def test_incomplete_or_unknown_vectors_are_unscored(vector):
    assert base_score(vector) is None


def test_roundup_avoids_floating_point_artifacts():
    assert roundup(Decimal("4.0")) == Decimal("4.0")
    assert roundup(Decimal("4.02")) == Decimal("4.1")
    assert roundup(Decimal("4.000001")) == Decimal("4.0")
