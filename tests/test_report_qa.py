import copy

from packages.domain.report_qa import check_release
from tests.test_redaction import GITHUB, PASSWORD
from tests.test_report_export import CONTENT, SNAPSHOT


def checks(result):
    return sorted({issue.check for issue in result.blockers})


def test_a_clean_snapshot_passes():
    result = check_release(CONTENT, SNAPSHOT)
    assert result.passed, result.blockers


def test_secrets_placeholders_and_fixtures_are_blocked_without_repeating_them():
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["summary"] = f"Token seen: {GITHUB}"
    content["findings"][1]["summary"] = "TODO: describe impact"
    content["scope"]["authorization_reference"] = "SYNTHETIC-FIXTURE-ONLY"
    result = check_release(content, SNAPSHOT)
    assert checks(result) == ["placeholder", "secret"]
    assert all(GITHUB not in issue.detail + issue.where for issue in result.blockers)


def test_unsupported_claims_in_the_narrative_block_release():
    narrative = {
        "sections": [
            {
                "heading": "Summary",
                "paragraphs": [
                    {"text": "Fine.", "claims": [{"finding_id": "f1"}], "problems": []},
                    {"text": "Bad.", "claims": [], "problems": ["no_claims: x"]},
                ],
            }
        ]
    }
    result = check_release(CONTENT, SNAPSHOT, narrative)
    assert [(i.check, i.where, i.detail) for i in result.blockers] == [
        ("unsupported_claim", "narrative section 1 paragraph 2", "no_claims")
    ]
    leaked = copy.deepcopy(narrative)
    leaked["sections"][0]["paragraphs"][0]["text"] = f"password: {PASSWORD}"
    assert "secret" in checks(check_release(CONTENT, SNAPSHOT, leaked))


def test_missing_references_and_inconsistent_scores_are_blocked():
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["evidence"] = []
    content["findings"][1]["affected"] = []
    content["findings"][1]["severity"]["rating"] = "critical"
    result = check_release(content, SNAPSHOT)
    assert checks(result) == ["inconsistent_score", "missing_reference"]
    contradicted = copy.deepcopy(CONTENT)
    contradicted["findings"][0]["evidence"].append(
        {**contradicted["findings"][0]["evidence"][0], "relation": "contradicts"}
    )
    assert [w.check for w in check_release(contradicted, SNAPSHOT).warnings] == [
        "contradiction"
    ]


def test_raw_fields_and_random_looking_secrets_are_blocked():
    """Escaping in an export must not hide a secret; random keys are not exempt."""
    for summary in (
        "api_key: Qw7rKzP2x",
        "NT hash 8846f7eaee8fb117ad06bdd830b7586c found",
        "key " + "".join("Ab3dE9fG2hJ7kL4m"[i % 16] + str(i % 7) for i in range(20)),
    ):
        content = copy.deepcopy(CONTENT)
        content["findings"][0]["summary"] = summary
        result = check_release(content, SNAPSHOT)
        assert "secret" in checks(result), summary
    # The digests and IDs the report prints on purpose do not block it.
    assert check_release(CONTENT, SNAPSHOT).passed


def test_the_engagement_name_is_scanned_raw():
    content = copy.deepcopy(CONTENT)
    content["engagement"]["name"] = "api_key: Qw7rKzP2x"
    assert "secret" in checks(check_release(content, SNAPSHOT))


def test_a_snapshot_without_a_signed_authorization_cannot_be_released():
    content = copy.deepcopy(CONTENT)
    del content["scope"]["client_authorizer"]
    assert checks(check_release(content, SNAPSHOT)) == ["authorization"]
    content = copy.deepcopy(CONTENT)
    content["scope"]["authorization_signed_at"] = None
    assert checks(check_release(content, SNAPSHOT)) == ["authorization"]


def test_a_revoked_authorization_blocks_release():
    result = check_release(CONTENT, SNAPSHOT, scope_revoked=True)
    assert [(i.check, i.detail) for i in result.blockers] == [
        (
            "authorization",
            "the scope revision is no longer approved (revoked, or reset by a stop); take a new snapshot under the current scope",
        )
    ]


def test_evidence_that_resolves_to_no_stored_artifact_blocks_release():
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["evidence"][0]["artifact_sha256"] = None
    assert checks(check_release(content, SNAPSHOT)) == ["orphaned_evidence"]


def test_a_model_finding_needs_a_manual_validation_to_be_released():
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["origin"] = "model"
    assert "manual_validation" in checks(check_release(content, SNAPSHOT))
    content["findings"][0]["validations"] = [
        {
            "method": "manual_reproduction",
            "limitations": "Tested from the internal segment only",
            "validated_by": "u2",
            "validated_at": "2026-12-02T10:00:00+00:00",
            "evidence_link_id": "l1",
        }
    ]
    result = check_release(content, SNAPSHOT)
    assert result.passed, result.blockers


def test_business_rationale_and_validation_limits_are_scanned_for_secrets():
    """Review note on P-08: free text the report prints is scanned unescaped."""
    for field in ("business", "validations"):
        content = copy.deepcopy(CONTENT)
        if field == "business":
            content["findings"][0]["business"] = {
                "priority": "P1",
                "criticality": "high",
                "exposure": "internet",
                "rationale": f"Admin token {GITHUB}",
            }
        else:
            content["findings"][0]["validations"] = [
                {
                    "method": "manual_reproduction",
                    "limitations": f"Used password {PASSWORD} only",
                    "validated_at": "2026-12-02T10:00:00+00:00",
                }
            ]
        result = check_release(content, SNAPSHOT)
        assert "secret" in checks(result), field


def test_every_reported_finding_names_its_reviewer():
    """P-11: a finding without a reviewer or review time is untraceable."""
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["review"]["reviewed_by"] = "None"
    assert "untraceable" in checks(check_release(content, SNAPSHOT))
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["review"]["reviewed_at"] = None
    assert "untraceable" in checks(check_release(content, SNAPSHOT))


def test_the_report_lists_assets_it_cannot_speak_for():
    from packages.domain.report_export import render

    content = copy.deepcopy(CONTENT)
    content["limitations"].update(
        inaccessible_assets=["192.0.2.13"],
        inaccessible_assets_truncated=False,
        unassessed_assets=["192.0.2.13", "192.0.2.14"],
        unassessed_assets_truncated=True,
    )
    text = render("report.md", content, SNAPSHOT)
    assert "not reachable in any evidence (no open port seen): 192.0.2.13." in text
    assert (
        "no check passed or failed: 192.0.2.13, 192.0.2.14 and more not listed." in text
    )
    assert "Reviewed by " in text
