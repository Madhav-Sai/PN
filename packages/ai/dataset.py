"""Checks for a realistic evaluation dataset (P-12).

    python -m packages.ai.dataset fixtures/eval-dataset/example-v1

A dataset is a directory with `manifest.json`. It may hold only evidence that a
client consented to for evaluation, de-identified, and labelled by people other
than the evidence's author. The check refuses the dataset when:

* an item's source has no consent record, or the consent has expired;
* an item is not marked de-identified, or its excerpt still trips the redactor;
* an item has fewer than two labels from distinct labellers, or its author labelled it;
* development and test share content (SHA-256) or an asset family (train/test overlap);
* a stratum value (platform, severity, evidence quality) seen in development is
  missing from test, so results could not be reported per stratum.

It reports counts per split and stratum and the labellers' agreement (Cohen's
kappa), which P-13 reports next to precision and recall. The real dataset comes
from the owner (consented client evidence); `example-v1` is synthetic.
"""

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.domain.redaction import redact_text

STRATA = ("platform", "severity", "evidence_quality")
SPLITS = ("development", "test")


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa for two labellers; None when undefined."""
    if not pairs:
        return None
    total = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / total
    first = Counter(a for a, _ in pairs)
    second = Counter(b for _, b in pairs)
    expected = sum(first[k] * second[k] for k in set(first) | set(second)) / (
        total * total
    )
    if expected == 1:
        return None
    return round((observed - expected) / (1 - expected), 3)


def check(manifest: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    problems: list[str] = []
    consent = {c["source_id"]: c for c in manifest.get("consent", [])}
    items = manifest.get("items", [])
    seen: dict[str, dict[str, set[str]]] = {
        split: {"sha": set(), "family": set()} for split in SPLITS
    }
    strata: dict[str, dict[str, Counter[str]]] = {
        split: {name: Counter() for name in STRATA} for split in SPLITS
    }
    pairs: list[tuple[str, str]] = []
    for item in items:
        where = f"item {item.get('id')}"
        split = item.get("split")
        if split not in SPLITS:
            problems.append(f"{where}: split must be development or test")
            continue
        record = consent.get(item.get("source_id"))
        if record is None:
            problems.append(f"{where}: no consent for source {item.get('source_id')}")
        elif datetime.fromisoformat(record["expires_at"]) <= now:
            problems.append(f"{where}: consent for {item['source_id']} has expired")
        if item.get("deidentified") is not True:
            problems.append(f"{where}: not marked de-identified")
        if redact_text(str(item.get("excerpt", ""))).hits:
            problems.append(f"{where}: excerpt still contains a secret or identifier")
        labels = item.get("labels", [])
        labellers = {label["labeller"] for label in labels}
        if len(labellers) < 2:
            problems.append(f"{where}: needs two labels from different labellers")
        if item.get("authored_by") in labellers:
            problems.append(f"{where}: labelled by its own author")
        if len(labels) >= 2:
            pairs.append((labels[0]["label"], labels[1]["label"]))
        seen[split]["sha"].add(item.get("content_sha256", ""))
        seen[split]["family"].add(item.get("family", ""))
        for name in STRATA:
            strata[split][name][str(item.get(name))] += 1
    for key in ("sha", "family"):
        shared = seen["development"][key] & seen["test"][key]
        if shared:
            problems.append(
                f"train/test overlap by {'content' if key == 'sha' else 'family'}: "
                f"{sorted(shared)}"
            )
    for name in STRATA:
        missing = set(strata["development"][name]) - set(strata["test"][name])
        if missing:
            problems.append(f"test split lacks {name}: {sorted(missing)}")
    return {
        "dataset": manifest.get("dataset"),
        "version": manifest.get("version"),
        "items": {split: sum(strata[split]["platform"].values()) for split in SPLITS},
        "strata": {
            split: {name: dict(counter) for name, counter in strata[split].items()}
            for split in SPLITS
        },
        "labeller_agreement_kappa": kappa(pairs),
        "problems": problems,
        "passed": not problems,
    }


def main(argv: list[str]) -> int:
    directory = Path(argv[0])
    result = check(json.loads((directory / "manifest.json").read_text()))
    print(json.dumps(result, indent=1, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
