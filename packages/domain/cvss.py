"""CVSS v3.1 base score, implemented from the FIRST specification.

Only complete, well-formed v3.1 base vectors are scored. Anything missing or
unknown returns None ("unscored"); no metric is ever defaulted.
"""

from dataclasses import dataclass
from decimal import Decimal

PREFIX = "CVSS:3.1/"
# Names this scoring code; stored with every score. Change it when the arithmetic changes.
CALCULATOR = "pn-cvss31-1"
WEIGHTS: dict[str, dict[str, Decimal]] = {
    "AV": {
        "N": Decimal("0.85"),
        "A": Decimal("0.62"),
        "L": Decimal("0.55"),
        "P": Decimal("0.2"),
    },
    "AC": {"L": Decimal("0.77"), "H": Decimal("0.44")},
    "UI": {"N": Decimal("0.85"), "R": Decimal("0.62")},
    "C": {"H": Decimal("0.56"), "L": Decimal("0.22"), "N": Decimal("0")},
    "I": {"H": Decimal("0.56"), "L": Decimal("0.22"), "N": Decimal("0")},
    "A": {"H": Decimal("0.56"), "L": Decimal("0.22"), "N": Decimal("0")},
}
PRIVILEGES = {
    "U": {"N": Decimal("0.85"), "L": Decimal("0.62"), "H": Decimal("0.27")},
    "C": {"N": Decimal("0.85"), "L": Decimal("0.68"), "H": Decimal("0.5")},
}
ORDER = ("AV", "AC", "PR", "UI", "S", "C", "I", "A")


@dataclass(frozen=True)
class CvssScore:
    version: str
    vector: str
    score: Decimal
    severity: str


def roundup(value: Decimal) -> Decimal:
    """Specification 3.1 Appendix A: avoid floating-point surprises with integers."""
    scaled = int((value * 100000).to_integral_value(rounding="ROUND_HALF_EVEN"))
    if scaled % 10000 == 0:
        return Decimal(scaled) / 100000
    return Decimal((scaled // 10000) + 1) / 10


def severity(score: Decimal) -> str:
    if score == 0:
        return "none"
    if score < 4:
        return "low"
    if score < 7:
        return "medium"
    if score < 9:
        return "high"
    return "critical"


def parse(vector: str) -> dict[str, str] | None:
    if not vector.startswith(PREFIX):
        return None
    metrics: dict[str, str] = {}
    for part in vector[len(PREFIX) :].split("/"):
        key, _, value = part.partition(":")
        if key in metrics or not value:
            return None
        metrics[key] = value
    if tuple(metrics) != ORDER:
        return None  # Base metrics only, all present, in canonical order.
    if metrics["S"] not in ("U", "C") or metrics["PR"] not in PRIVILEGES["U"]:
        return None
    for key, table in WEIGHTS.items():
        if metrics[key] not in table:
            return None
    return metrics


def base_score(vector: str | None) -> CvssScore | None:
    """Score a complete CVSS 3.1 base vector, or return None when it cannot be scored."""
    if not vector:
        return None
    metrics = parse(vector.strip())
    if metrics is None:
        return None
    scope_changed = metrics["S"] == "C"
    iss = 1 - (
        (1 - WEIGHTS["C"][metrics["C"]])
        * (1 - WEIGHTS["I"][metrics["I"]])
        * (1 - WEIGHTS["A"][metrics["A"]])
    )
    if scope_changed:
        impact = (
            Decimal("7.52") * (iss - Decimal("0.029"))
            - Decimal("3.25") * (iss - Decimal("0.02")) ** 15
        )
    else:
        impact = Decimal("6.42") * iss
    exploitability = (
        Decimal("8.22")
        * WEIGHTS["AV"][metrics["AV"]]
        * WEIGHTS["AC"][metrics["AC"]]
        * PRIVILEGES[metrics["S"]][metrics["PR"]]
        * WEIGHTS["UI"][metrics["UI"]]
    )
    if impact <= 0:
        score = Decimal("0.0")
    elif scope_changed:
        score = roundup(min(Decimal("1.08") * (impact + exploitability), Decimal(10)))
    else:
        score = roundup(min(impact + exploitability, Decimal(10)))
    score = score.quantize(Decimal("0.1"))
    return CvssScore("3.1", vector.strip(), score, severity(score))
