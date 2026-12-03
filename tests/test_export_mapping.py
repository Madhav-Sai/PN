import copy
import json

import pytest

from packages.domain.export_mapping import dry_run, load_template
from tests.test_report_export import CONTENT, SHA


def test_dry_run_maps_every_field_from_the_snapshot_only():
    template = load_template()
    assert template.verified_against is None  # Honest about the unverified template.
    result = dry_run(CONTENT, template)
    assert [f["finding_id"] for f in result["findings"]] == ["f1", "f2", "f3"]
    first = result["findings"][0]
    assert first["payload"]["pn_finding_id"] == "f1"
    assert first["payload"]["affected_components"] == ["192.0.2.10"]
    assert first["payload"]["references"] == [f"{SHA}:/observations/0"]
    assert first["problems"] == []
    assert result["exportable"] is True
    assert dry_run(CONTENT, template) == result


def test_problems_are_reported_per_field_and_block_the_export():
    content = copy.deepcopy(CONTENT)
    content["findings"][0]["title"] = "x" * 201
    content["findings"][1]["affected"] = []
    result = dry_run(content, load_template())
    problems = {f["finding_id"]: f["problems"] for f in result["findings"]}
    assert problems["f2"] == ["title: longer than 200 characters"]
    assert problems["f1"] == ["affected_components: required value missing"]
    assert result["exportable"] is False


def test_a_template_must_carry_the_finding_id(tmp_path):
    bad = json.loads(load_template().model_dump_json())
    bad["fields"] = [f for f in bad["fields"] if f["source"] != "finding_id"]
    path = tmp_path / "t.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="finding ID"):
        load_template(path)


def test_the_reconciliation_field_must_be_exactly_pn_finding_id(tmp_path):
    bad = json.loads(load_template().model_dump_json())
    for field in bad["fields"]:
        if field["source"] == "finding_id":
            field["name"] = "external_ref"  # The exporter reads pn_finding_id.
    path = tmp_path / "t.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="pn_finding_id"):
        load_template(path)
