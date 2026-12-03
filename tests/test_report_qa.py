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
