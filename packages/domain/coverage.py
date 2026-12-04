"""Deterministic methodology coverage, per design/docs/05-assessment-workflows.md.

Applicable = all checks - not_applicable. Completion = (pass + fail) / applicable.
Pending (not assessed), blocked, partial and inconclusive stay in the denominator
and never count as done: missing or unreachable data never implies a pass (P-04).
A zero denominator is reported as N/A, never as 0% or 100%.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction

ASSESSED = frozenset({"pass", "fail"})
KNOWN = frozenset(
    {
        "pending",
        "pass",
        "fail",
        "partial",
        "blocked",
        "not_applicable",
        "inconclusive",
    }
)


@dataclass(frozen=True)
class Coverage:
    total: int
    applicable: int
    assessed: int
    by_status: dict[str, int]
    completion: Fraction | None

    @property
    def percent(self) -> str:
        if self.completion is None:
            return "N/A"
        # Round half down so incomplete work is never shown rounded up to 100%.
        tenths = (self.completion * 1000).numerator // (
            self.completion * 1000
        ).denominator
        return f"{tenths // 10}.{tenths % 10}%"


def coverage(statuses: Iterable[str]) -> Coverage:
    counts = Counter(statuses)
    unknown = set(counts) - KNOWN
    if unknown:
        raise ValueError(f"unknown check status: {sorted(unknown)}")
    total = sum(counts.values())
    applicable = total - counts["not_applicable"]
    assessed = counts["pass"] + counts["fail"]
    return Coverage(
        total=total,
        applicable=applicable,
        assessed=assessed,
        by_status={status: counts[status] for status in sorted(KNOWN)},
        completion=Fraction(assessed, applicable) if applicable else None,
    )


@dataclass(frozen=True)
class AssetCoverage:
    in_scope_assets: int
    assessed_assets: int
    completion: Fraction | None


def asset_coverage(in_scope: set[str], assessed: set[str]) -> AssetCoverage:
    """Assets with at least one assessed check, tracked separately from check coverage."""
    covered = len(assessed & in_scope)
    return AssetCoverage(
        len(in_scope), covered, Fraction(covered, len(in_scope)) if in_scope else None
    )
