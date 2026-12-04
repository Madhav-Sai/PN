"""Business priority, kept apart from technical severity (P-08).

CVSS describes the technical severity of a weakness. How much it matters to this
client depends on context only the analyst and client know: how critical the
affected system is and how exposed it is. Priority is computed from the CVSS
rating and that context by a fixed table, never the other way round, and it is
"unknown" whenever any input is missing. CVSS is never adjusted.
"""

from typing import Literal

Criticality = Literal["low", "medium", "high", "critical", "unknown"]
Exposure = Literal["isolated", "internal", "internet", "unknown"]
Priority = Literal["P1", "P2", "P3", "P4", "unknown"]
RULE_VERSION = "pn-business-priority-1"

_SEVERITY = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
_CRITICALITY = {"low": 0, "medium": 1, "high": 2, "critical": 3}
_EXPOSURE = {"isolated": 0, "internal": 1, "internet": 2}


def priority(rating: str | None, criticality: str, exposure: str) -> Priority:
    """P1 is most urgent. Unknown or unscored inputs give "unknown", never a guess."""
    if (
        rating not in _SEVERITY
        or criticality not in _CRITICALITY
        or exposure not in _EXPOSURE
    ):
        return "unknown"
    if rating == "none":
        return "P4"
    points = _SEVERITY[rating] + _CRITICALITY[criticality] + _EXPOSURE[exposure]
    # 1..9 points: 7-9 P1, 5-6 P2, 3-4 P3, 1-2 P4. For example, a high-severity
    # weakness on a high-criticality internet-facing system (7) is P1.
    if points >= 7:
        return "P1"
    if points >= 5:
        return "P2"
    if points >= 3:
        return "P3"
    return "P4"
