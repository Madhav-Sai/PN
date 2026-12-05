"""Deterministic Markdown and CSV exports of a report snapshot (M6-10).

Every number, date and reference comes from the snapshot's content; nothing is read
from live tables and nothing is generated. The same snapshot always gives the same
bytes. Text that came from analysts or evidence is escaped so it cannot add Markdown
structure or HTML, and CSV cells cannot start a spreadsheet formula.
"""

import csv
import io
import re
from collections.abc import Iterable
from typing import Any

RATING_ORDER = ("critical", "high", "medium", "low", "none", "unscored")
STATUS_ORDER = (
    "pass",
    "fail",
    "partial",
    "inconclusive",
    "blocked",
    "pending",
    "not_applicable",
)
# P-04: "pending" means nobody has assessed the check yet.
STATUS_LABELS = {"pending": "not assessed"}
MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>()#+!|~])")
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def md(value: object) -> str:
    """One line of literal text: specials escaped, line breaks collapsed."""
    text = "" if value is None else str(value)
    text = " ".join(text.split())
    return MD_SPECIAL.sub(r"\\\1", text)


def cell(value: object) -> str:
    """A CSV cell that a spreadsheet shows as text, never runs as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_START) else text


def _rank(finding: dict[str, Any]) -> tuple[int, str, str]:
    rating = finding["severity"]["rating"]
    order = RATING_ORDER.index(rating) if rating in RATING_ORDER else len(RATING_ORDER)
    return order, finding["title"], finding["id"]


def ordered_findings(content: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(content["findings"], key=_rank)


def _table(header: list[str], rows: Iterable[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def release_line(release: dict[str, Any] | None) -> str:
    """Whether this text is the released report, stated in the report itself."""
    if release is None:
        return "**DRAFT: not released. Not for distribution.**"
    line = (
        f"Released {md(release['approved_at'])} by reviewer `{release['approved_by']}` "
        f"(release `{release['id']}`)"
    )
    if release.get("amends_release_id"):
        line += f", amending release `{release['amends_release_id']}`"
    return line + "."


def render_markdown(
    content: dict[str, Any],
    snapshot: dict[str, Any],
    release: dict[str, Any] | None = None,
) -> str:
    """The technical report: facts only, in a fixed order, marked draft or released."""
    engagement = content["engagement"]
    scope = content["scope"]
    method = content["methodology"]
    coverage = content["coverage"]
    checks = coverage["checks"]
    lines: list[str] = [
        f"# {md(engagement['name'])}: assessment report data",
        "",
        release_line(release),
        "",
        f"Snapshot revision {snapshot['revision']}, taken {md(content['taken_at'])}, "
        f"SHA-256 `{snapshot['content_sha256']}`.",
        "",
        "## Scope",
        "",
        f"- Scope revision: {scope['revision']} (approved {md(scope['approved_at'])})",
        f"- Authorization reference: {md(scope['authorization_reference'])}",
        f"- Authorized by: {md(scope.get('client_authorizer') or 'not recorded')}"
        f" (signed {md(scope.get('authorization_signed_at') or 'not recorded')})",
        f"- Authorized window: {md(scope['starts_at'])} to {md(scope['expires_at'])}",
        f"- Targets: {', '.join(md(t) for t in scope['targets']) or 'none'}",
        f"- Exclusions: {', '.join(md(t) for t in scope['exclusions']) or 'none'}",
        f"- Methodology: {md(method['catalog'])} {md(method['version'])}",
        "",
        "## Summary",
        "",
    ]
    distribution = content["severity_distribution"]
    lines += _table(
        ["Rating", "Findings"],
        ([rating, str(distribution.get(rating, 0))] for rating in RATING_ORDER),
    )
    not_reported = content["findings_not_reported"]
    lines += [
        "",
        f"Reported findings: {len(content['findings'])}. Not reported (not confirmed): "
        + ", ".join(
            f"{status.replace('_', ' ')} {count}"
            for status, count in sorted(not_reported.items())
        )
        + ".",
        "",
        "## Coverage",
        "",
        f"{checks['completion']} of applicable checks assessed ({checks['assessed']} of "
        f"{checks['applicable']}). Assets with an assessed check: "
        f"{coverage['assessed_assets']} of {coverage['in_scope_assets']} "
        f"({coverage['asset_completion']}).",
        "",
    ]
    lines += _table(
        [
            "Category",
            *[STATUS_LABELS.get(s, s.replace("_", " ")) for s in STATUS_ORDER],
            "Completion",
        ],
        (
            [
                md(name.replace("_", " ")),
                *[str(block["by_status"].get(s, 0)) for s in STATUS_ORDER],
                block["completion"],
            ]
            for name, block in sorted(coverage["by_category"].items())
        ),
    )
    limits = content["limitations"]
    excluded = limits["excluded_checks"]
    lines += ["", "## Limitations", ""]
    lines += [f"- {md(text)}" for text in limits["standing"]]
    lines += [
        f"- Checks on assets no longer in scope, not counted: "
        f"{excluded['out_of_scope_assets']}.",
        f"- Checks from other methodology versions, not counted: "
        f"{excluded['other_catalog_versions']}.",
    ]
    for item in limits["open_checks"]:
        lines.append(
            f"- {md(item['check_id'])} {md(item['title'])}: "
            f"{md(item['status'].replace('_', ' '))}"
            f"{'' if item['asset_id'] is None else ' on asset ' + md(item['asset_id'])}. "
            f"Reason: {md(item['rationale'] or 'none recorded')}. "
            f"Limitation: {md(item['limitation'])}"
        )
    if limits["open_checks_truncated"]:
        lines.append("- Further open checks are not listed in this snapshot.")
    # P-11: in-scope assets this report cannot speak for.
    for key, label in (
        (
            "inaccessible_assets",
            "In scope but not reachable in any evidence (no open port seen)",
        ),
        ("unassessed_assets", "In scope with no check passed or failed"),
    ):
        if key not in limits:
            continue  # Snapshots taken before P-11.
        names = limits[key]
        more = " and more not listed" if limits.get(f"{key}_truncated") else ""
        lines.append(f"- {label}: {', '.join(md(n) for n in names) or 'none'}{more}.")
    lines += ["", "## Findings", ""]
    if not content["findings"]:
        lines.append("No confirmed findings.")
    for number, finding in enumerate(ordered_findings(content), start=1):
        severity = finding["severity"]
        score = (
            f"{severity['score']} ({severity['rating']}), `{severity['vector']}`"
            if severity["vector"]
            else "not scored"
        )
        lines += [
            f"### {number}. {md(finding['title'])}",
            "",
            f"- Finding: `{finding['id']}` revision {finding['revision']}",
            f"- Category: {md(finding['category'])}"
            + (f", {md(finding['cwe'])}" if finding["cwe"] else ""),
            f"- CVSS 3.1 base: {score}",
            f"- Severity rationale: {md(severity['rationale'] or 'none recorded')}",
            f"- Review: {md(finding['review']['reason'])} "
            f"({md(finding['review']['reviewed_at'])})",
            "",
            md(finding["summary"]),
            "",
            "Affected:",
            "",
        ]
        lines += [
            f"- {md(item['asset'])} ({md(item['asset_type'])}), "
            f"{md(item['status'].replace('_', ' '))}"
            for item in finding["affected"]
        ] or ["- none recorded"]
        review = finding.get("review") or {}
        lines += [
            "",
            "Reviewed by "
            f"{md(review.get('reviewer_name') or review.get('reviewed_by') or 'nobody')} on "
            f"{md(review.get('reviewed_at') or 'no date')}: "
            f"{md(review.get('reason') or 'no reason recorded')}",
        ]
        lines += ["", "Evidence:", ""]
        lines += _table(
            [
                "Relation",
                "Source",
                "Observed (as stated in the file)",
                "Artifact SHA-256",
                "Locator",
            ],
            (
                [
                    md(e["relation"]),
                    md(_source(e)),
                    md(e.get("observed_at") or "not recorded"),
                    f"`{e['artifact_sha256']}`",
                    md(e["locator"]),
                ]
                for e in finding["evidence"]
            ),
        )
        context = finding.get("business") or {}
        if context.get("priority") in (None, "unknown"):
            lines += [
                "",
                "Business priority: unknown (criticality or exposure not recorded). "
                "CVSS is technical severity only.",
            ]
        else:
            lines += [
                "",
                f"Business priority: {md(context['priority'])} "
                f"(criticality {md(context['criticality'])}, "
                f"exposure {md(context['exposure'])}; {md(context.get('rationale') or '')}). "
                "CVSS is technical severity only.",
            ]
        checks = finding.get("validations") or []
        if checks:
            lines += ["", "Manual validation:", ""]
            lines += [
                f"- {md(v['method'].replace('_', ' '))} on {md(v['validated_at'])}; "
                f"limitations: {md(v['limitations'])}"
                for v in checks
            ]
        facts = finding.get("freshness") or {}
        notes = []
        if facts.get("stale"):
            notes.append(f"{len(facts['stale'])} item(s) observed over the age limit")
        if facts.get("undated"):
            notes.append(f"{len(facts['undated'])} item(s) with no stated time")
        if facts.get("drift"):
            notes.append(f"{len(facts['drift'])} item(s) contradicted by newer scans")
        if notes:
            lines += ["", f"Evidence freshness: {'; '.join(notes)}."]
        references = finding.get("vendor_references") or []
        if references:
            lines += ["", "Vendor references (matched to observed versions):", ""]
            lines += [
                f"- {md(v['advisory_id'])} {md(v['advisory_version'])} ({md(v['basis'])})"
                for v in references
            ]
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


SOURCE_LABELS = {
    "scanner_supplied": "parsed import",
    "analyst_supplied": "analyst",
    "vendor_reference": "vendor reference",
    "ai_inference": "AI inference",
    "deterministic_rule": "rule",
    "synthetic_fixture": "synthetic fixture",
}


def _source(evidence: dict[str, Any]) -> str:
    """Plain words for an evidence item's provenance (P-02). "Parsed import" means an
    import adapter read the file; it does not prove which tool produced the file."""
    label = SOURCE_LABELS.get(evidence.get("provenance") or "", "not recorded")
    parser = evidence.get("parser")
    return f"{label} by {parser}" if parser else label


def _csv(header: list[str], rows: Iterable[list[object]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([cell(value) for value in row])
    return out.getvalue()


def remediation_csv(content: dict[str, Any]) -> str:
    """One row per finding and affected asset, in report order."""
    rows = []
    for finding in ordered_findings(content):
        severity = finding["severity"]
        evidence = ";".join(
            f"{e['artifact_sha256']}:{e['locator']}" for e in finding["evidence"]
        )
        for item in finding["affected"] or [None]:
            rows.append(
                [
                    finding["id"],
                    finding["revision"],
                    finding["title"],
                    severity["rating"],
                    severity["score"],
                    severity["vector"],
                    finding["cwe"],
                    item["asset"] if item else "",
                    item["service_id"] if item else "",
                    item["status"] if item else "",
                    evidence,
                ]
            )
    return _csv(
        [
            "finding_id",
            "finding_revision",
            "title",
            "rating",
            "cvss_score",
            "cvss_vector",
            "cwe",
            "asset",
            "service_id",
            "instance_status",
            "evidence",
        ],
        rows,
    )


def coverage_csv(content: dict[str, Any]) -> str:
    coverage = content["coverage"]
    rows = [
        [
            name,
            *[block["by_status"].get(s, 0) for s in STATUS_ORDER],
            block["applicable"],
            block["assessed"],
            block["completion"],
        ]
        for name, block in sorted(coverage["by_category"].items())
    ]
    totals = coverage["checks"]
    rows.append(
        [
            "all",
            *[totals["by_status"].get(s, 0) for s in STATUS_ORDER],
            totals["applicable"],
            totals["assessed"],
            totals["completion"],
        ]
    )
    return _csv(
        ["category", *STATUS_ORDER, "applicable", "assessed", "completion"], rows
    )


EXPORTS = {
    "report.md": ("text/markdown; charset=utf-8", "markdown"),
    "remediation.csv": ("text/csv; charset=utf-8", "remediation"),
    "coverage.csv": ("text/csv; charset=utf-8", "coverage"),
}


def render(
    name: str,
    content: dict[str, Any],
    snapshot: dict[str, Any],
    release: dict[str, Any] | None = None,
) -> str:
    kind = EXPORTS[name][1]
    if kind == "markdown":
        return render_markdown(content, snapshot, release)
    if kind == "remediation":
        return remediation_csv(content)
    return coverage_csv(content)
