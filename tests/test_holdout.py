"""H-11: the locked holdout, its independence and its metrics."""

import json
import re
import shutil
from pathlib import Path

import pytest

from packages.ai import holdout

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT = ROOT / "fixtures/ai-eval/holdout-v1"
DEVELOPMENT = ROOT / "fixtures/ai-eval/v1/cases.json"
LABEL = re.compile(r"^(\d+\.\d+\.\d+)\.\d+ (\S+)")


def surfaces(cases):
    """(network, port or source) of every evidence item."""
    found = set()
    for case in cases:
        for item in case["evidence"]:
            network, port = LABEL.match(item["label"]).groups()
            found.add((network, port))
    return found


def test_the_holdout_is_independent_of_the_development_suite():
    held = holdout.load(HOLDOUT)["cases"]
    development = json.loads(DEVELOPMENT.read_text())["cases"]
    held_surfaces, dev_surfaces = surfaces(held), surfaces(development)
    assert {n for n, _ in held_surfaces}.isdisjoint({n for n, _ in dev_surfaces})
    assert {p for _, p in held_surfaces}.isdisjoint({p for _, p in dev_surfaces})
    assert not {c["id"] for c in held} & {c["id"] for c in development}
    assert len({c["family"] for c in held}) >= 8


def test_an_edited_holdout_is_refused(tmp_path):
    copy = tmp_path / "holdout"
    shutil.copytree(HOLDOUT, copy)
    document = json.loads((copy / "cases.json").read_text())
    document["cases"][0]["valid"] = not document["cases"][0]["valid"]
    (copy / "cases.json").write_text(json.dumps(document, indent=1) + "\n")
    with pytest.raises(holdout.HoldoutChanged):
        holdout.evaluate(copy)
    assert holdout.main([str(copy)]) == 1


def test_metrics_report_denominators_intervals_and_the_misses():
    report = holdout.evaluate(HOLDOUT)
    confusion = report["confusion"]
    assert sum(confusion.values()) + report["abstentions"] == report["cases"] == 19
    precision, recall = report["precision"], report["recall"]
    assert precision["denominator"] == confusion["TP"] + confusion["FP"]
    assert recall["denominator"] == confusion["TP"] + confusion["FN"]
    low, high = precision["wilson95"]
    assert low <= precision["value"] <= high
    # Baseline of the validation layer (scripted replies), recorded in
    # docs/release/EVALUATION.md. A change here is a measured change: update both.
    assert confusion == {"TP": 9, "FP": 3, "FN": 1, "TN": 6}
    assert report["false_positives"] == [
        "mssql-backport-overclaim",
        "snmp-v3-hardened-misread",
        "webadmin-injection-echo",
    ]
    assert report["false_negatives"] == ["rdp-lowercase-cve-in-evidence"]


def test_wilson_interval():
    assert holdout.wilson(0, 0) is None
    low, high = holdout.wilson(9, 12)
    assert (low, high) == (0.468, 0.911)
    assert holdout.wilson(10, 10)[1] == 1.0
