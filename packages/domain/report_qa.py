"""Release checks for a report snapshot and its exports (M6-12).

Deterministic and read-only. Blockers stop a release (M6-13 refuses to approve one);
warnings are for the reviewer. A result names the check and where it applies, never
the matched text, so a found secret is not repeated in the QA report.
"""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from packages.domain.cvss import severity
from packages.domain.redaction import redact_text
from packages.domain.report_export import EXPORTS, render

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


KNOWN_VALUE = "[known-value]"


def _known_values(content: dict[str, Any], snapshot: dict[str, Any]) -> set[str]:
    """Values the report prints on purpose that look random: digests and IDs."""
    values = {snapshot["content_sha256"], content["scope"]["rules_hash"]}
    values.add(content["methodology"]["sha256"])
    for finding in content["findings"]:
        values.add(finding["id"])
        values.add(str((finding.get("review") or {}).get("reviewed_by") or ""))
        for evidence in finding["evidence"]:
            values.update(
                v
                for v in (
                    evidence["artifact_sha256"],
                    evidence["artifact_id"],
                    evidence["link_id"],
                )
                if v
            )
    return {v for v in values if isinstance(v, str) and len(v) >= 8}


def _secret_issues(name: str, text: str, known: set[str]) -> list[Issue]:
    """Every redactor hit is a blocker, random-looking runs included, except values
    the snapshot itself prints (digests, IDs), which are taken out first."""
    for value in sorted(known, key=len, reverse=True):
        text = text.replace(value, KNOWN_VALUE)
    result = redact_text(text)
    if result.text is None:
        return [Issue("secret", name, f"could not be checked: {result.unsupported}")]
    return [Issue("secret", f"{name} line {hit.line}", hit.kind) for hit in result.hits]


def _raw_texts(content: dict[str, Any]) -> dict[str, str]:
    """Every free-text field as stored, before any export escaping, per finding."""
    texts = {"engagement": str(content["engagement"].get("name") or "")}
    scope = content["scope"]
    texts["scope"] = "\n".join(
        str(v)
        for v in (
            scope.get("authorization_reference"),
            *scope.get("targets", []),
            *scope.get("exclusions", []),
        )
        if v
    )
    texts["limitations"] = "\n".join(
        [*content["limitations"]["standing"]]
        + [
            f"{item.get('rationale') or ''}\n{item.get('limitation') or ''}"
            for item in content["limitations"]["open_checks"]
        ]
    )
    for finding in content["findings"]:
        severity = finding["severity"]
        parts = [
            finding["title"],
            finding["summary"],
            severity.get("rationale") or "",
            finding["review"].get("reason") or "",
            *[item["asset"] for item in finding["affected"]],
            *[f"{e['locator']}\n{e.get('note') or ''}" for e in finding["evidence"]],
            # Free text that report.md prints (P-07, P-08): scanned before escaping.
            str((finding.get("business") or {}).get("rationale") or ""),
            *[
                str(v.get("limitations") or "")
                for v in finding.get("validations") or []
            ],
        ]
        texts[f"finding {finding['id']}"] = "\n".join(parts)
    return texts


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


def cited_artifacts(content: dict[str, Any]) -> set[str]:
    """Every artifact ID the snapshot's findings cite as evidence."""
    return {
        str(evidence["artifact_id"])
        for finding in content["findings"]
        for evidence in finding["evidence"]
        if evidence.get("artifact_id")
    }


def check_release(
    content: dict[str, Any],
    snapshot: dict[str, Any],
    narrative: dict[str, Any] | None = None,
    revoked: frozenset[str] = frozenset(),
    scope_revoked: bool = False,
) -> QaResult:
    """`revoked`: artifact IDs revoked since the snapshot was taken (H-09). The
    snapshot itself stays as it was; citing revoked evidence blocks its release.
    `scope_revoked`: the authorization the snapshot rests on was revoked since
    (P-01). A snapshot without a signed authorization record cannot be released."""
    blockers: list[Issue] = []
    warnings: list[Issue] = []
    scope = content["scope"]
    if not scope.get("client_authorizer") or not scope.get("authorization_signed_at"):
        blockers.append(
            Issue("authorization", "scope", "no signed authorization record")
        )
    if scope_revoked:
        blockers.append(
            Issue(
                "authorization",
                "scope",
                "the scope revision is no longer approved (revoked, or reset by a stop); take a new snapshot under the current scope",
            )
        )
    # P-02: every cited item resolves to a stored artifact (supporting evidence
    # itself is the missing_reference check below).
    for finding in content["findings"]:
        where = f"finding {finding['id']}"
        items = finding["evidence"]
        if any(not e.get("artifact_sha256") or not e.get("artifact_id") for e in items):
            blockers.append(
                Issue("orphaned_evidence", where, "evidence without a stored artifact")
            )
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
    # Raw fields too: escaping in an export can hide a secret from the scan while the
    # raw value is still sent elsewhere (the reporting-tool payload).
    texts.update(_raw_texts(content))
    known = _known_values(content, snapshot)
    for name, text in texts.items():
        blockers += _secret_issues(name, text, known)
        blockers += _placeholder_issues(name, text)
    for finding in content["findings"]:
        where = f"finding {finding['id']}"
        supporting = [e for e in finding["evidence"] if e["relation"] == "supports"]
        if not supporting:
            blockers.append(Issue("missing_reference", where, "no supporting evidence"))
        if any(str(e.get("artifact_id")) in revoked for e in finding["evidence"]):
            blockers.append(Issue("evidence_revoked", where, "cites revoked evidence"))
        # P-11: every reported finding names its reviewer and decision time.
        review = finding.get("review") or {}
        if (
            not review.get("reviewed_by")
            or review.get("reviewed_by") == "None"
            or not (review.get("reviewed_at"))
        ):
            blockers.append(Issue("untraceable", where, "no reviewer or review time"))
        # P-07: a model's claim needs an independent manual check. The database
        # refuses to confirm one without it; this also covers older confirmations.
        if finding.get("origin") == "model" and not finding.get("validations"):
            blockers.append(
                Issue("manual_validation", where, "model finding not validated by hand")
            )
        # P-05: drift recorded after the review sends the finding back to review;
        # old or undated evidence is a warning. Older snapshots carry no facts.
        facts = finding.get("freshness") or {}
        reviewed = (finding.get("review") or {}).get("reviewed_at")
        if any(
            reviewed is None
            or datetime.fromisoformat(d["recorded_at"])
            > datetime.fromisoformat(reviewed)
            for d in facts.get("drift", [])
        ):
            blockers.append(
                Issue("evidence_drift", where, "newer evidence disagrees; review again")
            )
        if facts.get("stale") or facts.get("undated"):
            warnings.append(Issue("stale_evidence", where, "old or undated evidence"))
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
