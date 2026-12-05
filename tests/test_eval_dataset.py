"""P-12: the evaluation dataset checks refuse each way a dataset can be unsound."""

import copy
import json
from pathlib import Path

import pytest

from packages.ai.dataset import check, kappa

EXAMPLE = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "fixtures/eval-dataset/example-v1/manifest.json"
    ).read_text()
)


def test_the_synthetic_example_passes_and_reports_strata_and_agreement():
    result = check(EXAMPLE)
    assert result["passed"], result["problems"]
    assert result["items"] == {"development": 3, "test": 3}
    assert result["labeller_agreement_kappa"] is not None


def broken(change):
    manifest = copy.deepcopy(EXAMPLE)
    change(manifest)
    return check(manifest)["problems"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda m: m["consent"].clear(), "no consent"),
        (
            lambda m: m["consent"][0].update(expires_at="2020-01-01T00:00:00+00:00"),
            "has expired",
        ),
        (lambda m: m["items"][0].update(deidentified=False), "de-identified"),
        (
            lambda m: m["items"][0].update(excerpt="password=Sup3rS3cret!x for admin"),
            "still contains",
        ),
        (lambda m: m["items"][0]["labels"].pop(), "two labels"),
        (
            lambda m: m["items"][0]["labels"][0].update(labeller="analyst-a"),
            "its own author",
        ),
        (
            lambda m: m["items"][3].update(
                content_sha256=m["items"][0]["content_sha256"]
            ),
            "overlap by content",
        ),
        (
            lambda m: m["items"][3].update(family=m["items"][0]["family"]),
            "overlap by family",
        ),
        (lambda m: m["items"][3].update(platform="linux-other"), "test split lacks"),
    ],
)
def test_each_unsound_dataset_is_refused(change, expected):
    problems = broken(change)
    assert any(expected in p for p in problems), problems


def test_kappa():
    assert kappa([("a", "a"), ("b", "b")]) == 1.0
    assert kappa([]) is None
    assert kappa([("a", "b"), ("b", "a")]) == -1.0


def test_accuracy_report_states_denominators_abstentions_and_its_limits():
    """P-13 on the synthetic example: the shape of the real report."""
    from packages.ai.accuracy import CAVEAT, report

    predictions = {"ex-4": "finding", "ex-5": "abstain", "ex-6": "finding"}
    result = report(EXAMPLE, predictions)
    overall = result["groups"]["all"]
    assert result["caveat"] == CAVEAT and "this dataset only" in CAVEAT
    assert overall["items"] == 3
    assert overall["abstained"] == 1  # Never a success.
    assert overall["scored"] == 2
    assert overall["precision"] == {
        "value": 0.5,
        "n": 2,
        "ci95": overall["precision"]["ci95"],
    }
    assert overall["recall"]["n"] == 1 and overall["recall"]["value"] == 1.0
    assert overall["coverage"] == round(2 / 3, 3)
    assert "platform=linux" in result["groups"]
    assert result["groups"]["platform=windows"]["abstained"] == 1
