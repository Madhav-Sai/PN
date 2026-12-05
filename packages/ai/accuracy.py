"""Accuracy and uncertainty report over a checked dataset (P-13).

Input: the dataset manifest (P-12) and one prediction per test item: "finding",
"not_finding" or "abstain". The gold label is the labellers' agreed label; items
the labellers disagree on are counted as disagreement, not scored.

Reported overall and per stratum, always with denominators and 95% Wilson
intervals: precision, recall, abstentions (never counted as successes), coverage
(scored items / test items) and labeller disagreement. The report states that it
holds only for this dataset; it never claims accuracy in general.
"""

from collections import defaultdict
from typing import Any

from packages.ai.dataset import STRATA, check, kappa, labels_by_two
from packages.ai.holdout import wilson

CAVEAT = (
    "Measured on this dataset only, with these sample sizes. It does not show "
    "accuracy on other clients, platforms or tool versions."
)


def _scores(rows: list[tuple[str, str]]) -> dict[str, Any]:
    """rows: (gold, prediction) for scored, non-abstained items."""
    tp = sum(1 for g, p in rows if g == p == "finding")
    fp = sum(1 for g, p in rows if p == "finding" and g != "finding")
    fn = sum(1 for g, p in rows if g == "finding" and p != "finding")
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": {
            "value": round(tp / (tp + fp), 3) if tp + fp else None,
            "n": tp + fp,
            "ci95": wilson(tp, tp + fp),
        },
        "recall": {
            "value": round(tp / (tp + fn), 3) if tp + fn else None,
            "n": tp + fn,
            "ci95": wilson(tp, tp + fn),
        },
    }


PREDICTIONS = frozenset({"finding", "not_finding", "abstain"})


class Unsound(ValueError):
    """The dataset or the predictions cannot support a report."""


def report(manifest: dict[str, Any], predictions: dict[str, str]) -> dict[str, Any]:
    checked = check(manifest)
    if not checked["passed"]:
        raise Unsound("dataset fails its checks: " + "; ".join(checked["problems"][:5]))
    invalid = sorted(k for k, v in predictions.items() if v not in PREDICTIONS)
    if invalid:
        raise Unsound(f"predictions must be finding, not_finding or abstain: {invalid}")
    test = [i for i in manifest["items"] if i["split"] == "test"]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    groups["all"] = test
    for item in test:
        for name in STRATA:
            groups[f"{name}={item[name]}"].append(item)
    result: dict[str, Any] = {"caveat": CAVEAT, "groups": {}}
    for key, items in sorted(groups.items()):
        scored, abstained, disagreed, missing = [], 0, 0, 0
        pairs = []
        for item in items:
            two = labels_by_two(item)
            assert two is not None  # check() requires two distinct labellers.
            _, first, _, second = two
            pairs.append((first, second))
            labels = [first, second]
            if first != second:
                disagreed += 1
                continue
            prediction = predictions.get(item["id"])
            if prediction is None:
                missing += 1
            elif prediction == "abstain":
                abstained += 1
            else:
                scored.append((labels[0], prediction))
        result["groups"][key] = {
            "items": len(items),
            "scored": len(scored),
            "abstained": abstained,
            "unpredicted": missing,
            "labeller_disagreement": disagreed,
            "labeller_agreement_kappa": kappa(pairs),
            "coverage": round(len(scored) / len(items), 3) if items else None,
            **_scores(scored),
        }
    return result
