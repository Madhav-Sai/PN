import copy
import csv
import io

from packages.domain.report_export import (
    coverage_csv,
    md,
    remediation_csv,
    render,
    render_markdown,
)

SHA = "ab" * 32


def finding(fid, title, rating, score=None, vector=None, **extra):
    return {
        "id": fid,
        "revision": 3,
        "title": title,
        "category": "encryption",
        "summary": "Legacy TLS accepted.",
        "cwe": "CWE-327",
        "origin": "analyst",
        "uncertainty": "low",
        "severity": {
            "cvss_version": "3.1" if vector else None,
            "vector": vector,
            "score": score,
            "rating": rating,
            "rationale": "On-path attacker needed" if vector else None,
            "calculator": "pn-cvss31-1" if vector else None,
        },
        "review": {
            "reviewed_by": "r1",
            "reason": "Config export reviewed",
            "reviewed_at": "2026-12-02T10:00:00+00:00",
        },
        "affected": [
            {
                "instance_id": "i1",
                "asset_id": "a1",
                "asset_type": "ip",
                "asset": "192.0.2.10",
                "service_id": "s1",
                "status": "unknown",
            }
        ],
        "evidence": [
            {
                "link_id": "l1",
                "artifact_id": "art1",
                "artifact_sha256": SHA,
                "observation_id": None,
                "locator": "/observations/0",
                "relation": "supports",
                "note": None,
            }
        ],
        **extra,
    }


def block(by_status, applicable, assessed, completion):
    return {
        "total": sum(by_status.values()),
        "applicable": applicable,
        "assessed": assessed,
        "completion": completion,
        "by_status": by_status,
    }


CONTENT = {
    "schema": "pn.report-snapshot.v1",
    "taken_at": "2026-12-03T09:00:00+00:00",
    "engagement": {"id": "e1", "name": "Gateway review", "assessment_type": "network"},
    "scope": {
        "revision": 2,
        "rules_hash": "cd" * 32,
        "approved_at": "2026-12-01T10:00:00+00:00",
        "authorization_reference": "SOW-2026-17",
        "client_authorizer": "Synthetic client CISO",
        "authorization_signed_at": "2026-11-20T00:00:00Z",
        "ai_processing": "local_only",
        "starts_at": "2026-12-01T00:00:00Z",
        "expires_at": "2027-01-01T00:00:00Z",
        "targets": ["192.0.2.0/28"],
        "exclusions": ["192.0.2.9"],
        "allowed_activities": ["evidence_import"],
        "classification": "confidential",
    },
    "methodology": {"catalog": "pn-network-review", "version": "1.0.0", "sha256": SHA},
    "coverage": {
        "checks": block({"pass": 1, "fail": 1, "blocked": 1}, 3, 2, "66.6%"),
        "by_category": {"encryption": block({"pass": 1, "fail": 1}, 2, 2, "100.0%")},
        "in_scope_assets": 2,
        "assessed_assets": 1,
        "asset_completion": "50.0%",
        "catalog": "pn-network-review 1.0.0",
        "na_awaiting_approval": 0,
        "excluded": {"out_of_scope_assets": 4, "other_catalog_versions": 1},
        "limits": [],
        "limits_truncated": False,
    },
    "limitations": {
        "standing": ["No target-facing testing."],
        "open_checks": [
            {
                "id": "c1",
                "check_id": "NET-SVC-002",
                "title": "Management services",
                "category": "services",
                "asset_id": None,
                "status": "blocked",
                "rationale": "Host unreachable",
                "limitation": "Filtered services are not seen.",
            }
        ],
        "open_checks_truncated": False,
        "excluded_checks": {"out_of_scope_assets": 4, "other_catalog_versions": 1},
    },
    "findings": [
        finding(
            "f2",
            "Weak ciphers",
            "low",
            "3.1",
            "CVSS:3.1/AV:N/AC:H/PR:N/UI:R/S:U/C:L/I:N/A:N",
        ),
        finding(
            "f1",
            "Legacy TLS",
            "medium",
            "5.9",
            "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N",
        ),
        finding("f3", "Unscored banner", "unscored"),
    ],
    "severity_distribution": {
        "critical": 0,
        "high": 0,
        "medium": 1,
        "low": 1,
        "none": 0,
        "unscored": 1,
    },
    "findings_not_reported": {
        "candidate": 2,
        "needs_evidence": 0,
        "rejected": 1,
        "duplicate": 0,
    },
}
SNAPSHOT = {"revision": 4, "content_sha256": "ef" * 32}


def test_markdown_is_deterministic_and_states_the_snapshot_facts():
    text = render_markdown(CONTENT, SNAPSHOT)
    assert text == render_markdown(CONTENT, SNAPSHOT)
    for fact in (
        "Snapshot revision 4",
        "ef" * 32,
        "Scope revision: 2",
        "SOW-2026-17",
        "66.6% of applicable checks assessed (2 of 3)",
        "Assets with an assessed check: 1 of 2 (50.0%)",
        "| medium | 1 |",
        "| unscored | 1 |",
        "candidate 2",
        "rejected 1",
        "not counted: 4",
        "NET-SVC-002",
        "Host unreachable",
        f"`{SHA}`",
        "/observations/0",
        "On-path attacker needed",
    ):
        assert fact in text, fact
    # Highest rating first, then title; unscored last.
    order = [text.index(t) for t in ("Legacy TLS", "Weak ciphers", "Unscored banner")]
    assert order == sorted(order)


def test_markdown_escapes_text_from_analysts_and_evidence():
    hostile = {
        **CONTENT,
        "findings": [
            finding(
                "f9",
                "<script>alert(1)</script> | x\\n# Fake heading",
                "low",
                summary="[click](http://evil.example) **bold**\n\n## Injected",
            )
        ],
    }
    text = render_markdown(hostile, SNAPSHOT)
    assert "<script>" not in text and "\\<script\\>" in text
    assert "[click](" not in text and "\n## Injected" not in text
    assert md("a|b\nc") == "a\\|b c"


def test_csv_exports_match_the_snapshot_and_cannot_run_formulas():
    rows = list(csv.reader(io.StringIO(remediation_csv(CONTENT))))
    assert rows[0][0] == "finding_id"
    assert [r[0] for r in rows[1:]] == ["f1", "f2", "f3"]
    assert rows[1][3:6] == [
        "medium",
        "5.9",
        "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N",
    ]
    assert rows[1][10] == f"{SHA}:/observations/0"
    formula = {**CONTENT, "findings": [finding("f8", '=HYPERLINK("http://x")', "low")]}
    title = list(csv.reader(io.StringIO(remediation_csv(formula))))[1][2]
    assert title.startswith("'=")
    coverage = list(csv.reader(io.StringIO(coverage_csv(CONTENT))))
    # pass, fail, partial, inconclusive, blocked, pending, not_applicable, ...
    assert coverage[-1] == ["all", "1", "1", "0", "0", "1", "0", "0", "3", "2", "66.6%"]
    assert coverage[0][4] == "inconclusive"
    assert render("coverage.csv", CONTENT, SNAPSHOT) == coverage_csv(CONTENT)


def test_the_report_says_whether_it_is_released():
    draft = render_markdown(CONTENT, SNAPSHOT)
    assert "**DRAFT: not released. Not for distribution.**" in draft
    release = {
        "id": "rel-2",
        "approved_at": "2026-12-03T10:00:00+00:00",
        "approved_by": "rev-1",
        "amends_release_id": "rel-1",
    }
    released = render_markdown(CONTENT, SNAPSHOT, release)
    assert "DRAFT" not in released
    assert "release `rel-2`" in released and "amending release `rel-1`" in released


def test_report_shows_each_evidence_source_and_its_original_time():
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["evidence"][0].update(
        provenance="scanner_supplied",
        parser="nmap_xml",
        observed_at="2026-11-30T08:00:00+00:00",
    )
    content["findings"][0]["vendor_references"] = [
        {
            "advisory_id": "PN-ADV-0001",
            "advisory_version": "1",
            "basis": "version",
            "provenance": "vendor_reference",
        }
    ]
    text = render("report.md", content, SNAPSHOT)
    assert "| parsed import by nmap\\_xml |" in text
    assert "Observed (as stated in the file)" in text
    assert "2026-11-30T08:00:00\\+00:00" in text
    assert "PN-ADV-0001" in text
    # Older snapshots without provenance still render, plainly.
    assert "not recorded" in render("report.md", CONTENT, SNAPSHOT)
