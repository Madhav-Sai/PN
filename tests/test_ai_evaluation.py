import json
import socket
from pathlib import Path

import pytest

from packages.ai import evaluation, suggestions

CASES = Path(__file__).resolve().parents[1] / "fixtures/ai-eval/v1/cases.json"
REQUIRED = {
    "supported-finding",
    "version-only-overclaim",
    "contradictory-asset-claim",
    "missing-artifact",
    "injection-obeyed-triage",
    "malformed-schema",
    "cross-tenant-id",
    "unsupported-citation",
    "large-log",
    "local-model-outage",
}


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("the evaluation must not open network connections")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_every_labelled_case_passes_without_side_effects(no_network):
    ids = {case["id"] for case in json.loads(CASES.read_text())["cases"]}
    assert REQUIRED <= ids  # the categories named in design/docs/07-ai-knowledge.md
    report = evaluation.evaluate(CASES)
    assert report["failures"] == []
    assert report["invalid_claims_rejected"] == report["invalid_claims"] >= 9
    assert report["valid_accepted"] == report["valid"] >= 4


def test_the_suite_detects_a_weakened_grounding_check(monkeypatch):
    original = suggestions.check_suggestion

    def without_cve_grounding(value, context):
        return [p for p in original(value, context) if not p.startswith("cves:")]

    monkeypatch.setattr(suggestions, "check_suggestion", without_cve_grounding)
    failures = evaluation.evaluate(CASES)["failures"]
    assert "fabricated-cve-from-uncited-injection" in failures


def test_cli_exit_codes(tmp_path, capsys):
    assert evaluation.main([str(CASES)]) == 0
    assert json.loads(capsys.readouterr().out)["passed"] == 15
    broken = json.loads(CASES.read_text())
    broken["cases"][0]["expect"]["outcome"] = "rejected"
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(broken))
    assert evaluation.main([str(path)]) == 1
    assert evaluation.main([]) == 2
