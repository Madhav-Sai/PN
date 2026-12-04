"""Locked holdout evaluation with precision and recall (H-11).

    python -m packages.ai.holdout fixtures/ai-eval/holdout-v1

The holdout directory holds `cases.json` and `LOCK` (its SHA-256). The run refuses a
holdout whose bytes do not match the lock: a holdout is changed only by publishing a
new version, never edited in place, so it cannot be tuned against.

Each case is labelled `valid` (the scripted claim is actually correct) or not. The
positive class is "the pipeline accepted the claim":

    TP  accepted, valid        FP  accepted, invalid (a wrong claim got through)
    FN  rejected, valid        TN  rejected, invalid

Abstentions (rule-only, e.g. no model) are counted separately and are not successes.
Precision and recall are reported with their denominators and a 95% Wilson interval.
Asset families must not overlap the development suite.

Today the replies are scripted, so this measures the validation layer: how often a
wrong model claim gets past the checks and how often a right one is lost. With a
real model (H-10, owner hardware) the same cases and labels measure the model too.
"""

import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from packages.ai.evaluation import run_case


class HoldoutChanged(Exception):
    pass


def load(directory: Path) -> dict[str, Any]:
    raw = (directory / "cases.json").read_bytes()
    locked = (directory / "LOCK").read_text(encoding="utf-8").split()[0]
    if hashlib.sha256(raw).hexdigest() != locked:
        raise HoldoutChanged(
            f"{directory}: cases.json does not match LOCK; publish a new holdout "
            "version instead of editing this one"
        )
    document: dict[str, Any] = json.loads(raw)
    return document


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    if total == 0:
        return None
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    margin = (z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))) / (
        1 + z * z / total
    )
    return round(max(0.0, centre - margin), 3), round(min(1.0, centre + margin), 3)


def classify(case: dict[str, Any]) -> str:
    """TP, FP, FN, TN or ABSTAIN for one case."""
    result = run_case({**case, "expect": {"outcome": "suggested"}})
    if result.outcome == "rule_only":
        return "ABSTAIN"
    accepted = result.outcome in ("suggested", "proposed")
    if accepted:
        return "TP" if case["valid"] else "FP"
    return "FN" if case["valid"] else "TN"


def evaluate(directory: Path) -> dict[str, Any]:
    document = load(directory)
    outcomes = {case["id"]: classify(case) for case in document["cases"]}
    counts = Counter(outcomes.values())
    tp, fp, fn, tn = (counts[k] for k in ("TP", "FP", "FN", "TN"))
    families = sorted({case["family"] for case in document["cases"]})
    return {
        "suite": document["suite"],
        "version": document["version"],
        "cases": len(outcomes),
        "families": families,
        "confusion": {"TP": tp, "FP": fp, "FN": fn, "TN": tn},
        "abstentions": counts["ABSTAIN"],
        "precision": {
            "value": round(tp / (tp + fp), 3) if tp + fp else None,
            "numerator": tp,
            "denominator": tp + fp,
            "wilson95": wilson(tp, tp + fp),
        },
        "recall": {
            "value": round(tp / (tp + fn), 3) if tp + fn else None,
            "numerator": tp,
            "denominator": tp + fn,
            "wilson95": wilson(tp, tp + fn),
        },
        "false_positives": sorted(k for k, v in outcomes.items() if v == "FP"),
        "false_negatives": sorted(k for k, v in outcomes.items() if v == "FN"),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(
            "usage: python -m packages.ai.holdout <holdout directory>", file=sys.stderr
        )
        return 2
    try:
        report = evaluate(Path(argv[0]))
    except HoldoutChanged as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
