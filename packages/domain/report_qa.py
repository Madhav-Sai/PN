"""Release checks for a report snapshot and its exports (M6-12).

Deterministic and read-only. Blockers stop a release (M6-13 refuses to approve one);
warnings are for the reviewer. A result names the check and where it applies, never
the matched text, so a found secret is not repeated in the QA report.
"""

import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from packages.domain.cvss import severity
from packages.domain.redaction import Action, redact_text
from packages.domain.report_export import EXPORTS, render

# Flags that point at an exact long random run; those are not secrets by themselves
# here (artifact digests, hashes) and the exports print SHA-256 values on purpose.
LOCATED_FLAGS = frozenset({"high_entropy_string"})
PLACEHOLDERS = re.compile(
    r"(?i)\b(?:TODO|TBD|FIXME|XXX+|lorem ipsum|placeholder|insert [a-z ]{1,30} here)\b"
    r"|\[(?:insert|placeholder|tbd)[^\]]{0,60}\]|\{\{[^}]{0,60}\}\}"
    r"|SYNTHETIC-FIXTURE|synthetic fixture|example\.(?:com|org|net)\b"
)


@dataclass(frozen=True)
class Issue:
    check: str
    where: str
    detail: str


@dataclass(frozen=True)
class QaResult:
    blockers: tuple[Issue, ...]
    warnings: tuple[Issue, ...]

    @property
    def passed(self) -> bool:
        return not self.blockers


def _secret_issues(name: str, text: str) -> list[Issue]:
    result = redact_text(text)
    if result.text is None:
        return [Issue("secret", name, f"could not be checked: {result.unsupported}")]
    issues = []
    for hit in result.hits:
        if hit.action is Action.FLAGGED and hit.kind in LOCATED_FLAGS:
            continue
        issues.append(Issue("secret", f"{name} line {hit.line}", hit.kind))
    return issues


def _placeholder_issues(name: str, text: str) -> list[Issue]:
    issues = []
    for number, line in enumerate(text.split("\n"), start=1):
        if PLACEHOLDERS.search(line):
            issues.append(
                Issue(
                    "placeholder",
                    f"{name} line {number}",
                    "placeholder or fixture text",
                )
            )
    return issues


def _score_matches(finding: dict[str, Any]) -> bool:
    score = finding["severity"]["score"]
    rating = str(finding["severity"]["rating"])
    if score is None:
        return rating == "unscored"
    try:
        return severity(Decimal(score)) == rating
    except InvalidOperation:
        return False


def check_release(
    content: dict[str, Any],
    snapshot: dict[str, Any],
    narrative: dict[str, Any] | None = None,
) -> QaResult:
    blockers: list[Issue] = []
    warnings: list[Issue] = []
    texts = {name: render(name, content, snapshot) for name in EXPORTS}
    if narrative is not None:
        texts["narrative"] = "\n\n".join(
            paragraph["text"]
            for section in narrative["sections"]
            for paragraph in section["paragraphs"]
        )
        for s, section in enumerate(narrative["sections"], start=1):
            for p, paragraph in enumerate(section["paragraphs"], start=1):
                for problem in paragraph["problems"]:
                    blockers.append(
                        Issue(
                            "unsupported_claim",
                            f"narrative section {s} paragraph {p}",
                            problem.split(":", 1)[0],
                        )
                    )
    for name, text in texts.items():
        blockers += _secret_issues(name, text)
        blockers += _placeholder_issues(name, text)
    for finding in content["findings"]:
        where = f"finding {finding['id']}"
        supporting = [e for e in finding["evidence"] if e["relation"] == "supports"]
        if not supporting:
            blockers.append(Issue("missing_reference", where, "no supporting evidence"))
        if not finding["affected"]:
            blockers.append(Issue("missing_reference", where, "no affected asset"))
        if not _score_matches(finding):
            blockers.append(
                Issue("inconsistent_score", where, "rating does not match score")
            )
        if any(e["relation"] == "contradicts" for e in finding["evidence"]):
            warnings.append(Issue("contradiction", where, "has contradicting evidence"))
    keys = Counter(
        (f["title"].strip().lower(), tuple(sorted(a["asset"] for a in f["affected"])))
        for f in content["findings"]
    )
    for _, count in sorted(keys.items()):
        if count > 1:
            warnings.append(
                Issue(
                    "possible_duplicate", f"{count} findings", "same title and assets"
                )
            )
    if not content["findings"]:
        warnings.append(Issue("empty", "report", "no confirmed findings"))
    return QaResult(tuple(blockers), tuple(warnings))
