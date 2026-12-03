import json

from packages.ai.mock import MockProvider
from packages.ai.narrative import Outcome, build_request, draft_narrative
from packages.ai.router import ModelRouter
from tests.test_report_export import CONTENT


def answer(*paragraphs):
    return json.dumps(
        {"sections": [{"heading": "Findings", "paragraphs": list(paragraphs)}]}
    )


def para(text, *claims):
    return {"text": text, "claims": list(claims)}


def claim(finding_id, *links):
    return {"finding_id": finding_id, "evidence_link_ids": list(links)}


def test_valid_claims_pass_and_invalid_claims_are_flagged_per_paragraph():
    script = answer(
        para(
            "Legacy TLS is accepted on 192.0.2.10, rated medium (5.9).",
            claim("f1", "l1"),
        ),
        para("Everything is fine."),
        para("A ghost finding.", claim("f404")),
        para(
            "Weak ciphers, rated critical with 9.8 on 198.51.100.7.", claim("f2", "x9")
        ),
    )
    result = draft_narrative(ModelRouter(MockProvider([script])), CONTENT)
    assert result.outcome is Outcome.DRAFTED and result.invalid_paragraphs == 3
    first, uncited, ghost, wrong = result.draft["sections"][0]["paragraphs"]
    assert first["problems"] == []
    assert uncited["problems"] == ["no_claims: the paragraph cites no finding"]
    assert ghost["problems"] == ["unknown_finding: f404"]
    assert sorted(p.split(":")[0] for p in wrong["problems"]) == [
        "asset_not_cited",
        "evidence_not_of_finding",
        "rating_not_cited",
        "score_not_cited",
    ]


def test_malformed_output_is_repaired_once_then_refused():
    good = answer(para("Legacy TLS on 192.0.2.10.", claim("f1", "l1")))
    repaired = draft_narrative(ModelRouter(MockProvider(["not json", good])), CONTENT)
    assert repaired.outcome is Outcome.DRAFTED and repaired.invalid_paragraphs == 0
    extra = json.dumps({"sections": [], "approve": True})
    refused = draft_narrative(
        ModelRouter(MockProvider([extra, "still not json"])), CONTENT
    )
    assert refused.outcome is Outcome.REJECTED and refused.draft is None


def test_no_model_means_no_draft_and_findings_are_untrusted_input():
    assert draft_narrative(ModelRouter(), CONTENT).outcome is Outcome.RULE_ONLY
    request = build_request(CONTENT)
    assert all(m.untrusted for m in request.messages[1:])
    assert "f1" in request.messages[0].content


def test_a_claim_without_evidence_links_is_flagged():
    script = answer(para("Legacy TLS is accepted.", claim("f1")))
    result = draft_narrative(ModelRouter(MockProvider([script])), CONTENT)
    (only,) = result.draft["sections"][0]["paragraphs"]
    assert [p.split(":")[0] for p in only["problems"]] == ["no_evidence_cited"]
