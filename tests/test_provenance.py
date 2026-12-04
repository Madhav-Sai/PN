import pytest

from packages.domain.provenance import (
    Provenance,
    evidence_provenance,
    finding_provenance,
)


def test_evidence_provenance_comes_from_stored_facts():
    assert evidence_provenance("upload", "obs-1") is Provenance.SCANNER
    assert evidence_provenance("upload", None) is Provenance.ANALYST
    assert evidence_provenance("manual", None) is Provenance.ANALYST
    assert evidence_provenance("derived", None) is Provenance.ANALYST
    assert evidence_provenance("fixture", "obs-1") is Provenance.FIXTURE


def test_finding_provenance_separates_analyst_rule_and_ai():
    assert finding_provenance("analyst") is Provenance.ANALYST
    assert finding_provenance("rule") is Provenance.RULE
    assert finding_provenance("model") is Provenance.AI
    with pytest.raises(KeyError):
        finding_provenance("unknown")
