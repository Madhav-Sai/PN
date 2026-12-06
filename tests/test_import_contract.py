from pathlib import Path

import pytest
from pydantic import ValidationError

from apps.parser.registry import PARSERS
from apps.parser.sandbox import Limits, Status, run_parser
from packages.domain.imports import (
    ADAPTERS,
    AdapterStatus,
    AdapterUnavailable,
    ParsedImport,
    adapter_for,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = {
    "synthetic_network_v1": ROOT / "fixtures/network/v1/imports/network-summary.json",
    "nmap_xml": ROOT / "fixtures/nmap/v1/imports/nmap-scan.xml",
    "scanrunner": ROOT / "fixtures/scanrunner/1.7.3/scanrunner-results.zip",
    "nessus_v2": ROOT / "fixtures/nessus/v1/imports/nessus-scan.nessus",
    "greenbone_xml": ROOT / "fixtures/greenbone/v1/imports/greenbone-report.xml",
    "burp_xml": ROOT / "fixtures/burp/v1/imports/burp-issues.xml",
}


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_enabled_adapters_emit_output_that_satisfies_the_contract(name):
    adapter = ADAPTERS[name]
    assert adapter.status is AdapterStatus.ENABLED
    assert adapter.parser in PARSERS
    outcome = run_parser(
        adapter.parser, FIXTURES[name].read_bytes(), Limits(seconds=10)
    )
    assert outcome.status is Status.COMPLETED
    parsed = ParsedImport.model_validate(outcome.output)
    assert parsed.observations
    assert all(item.locator for item in parsed.observations)


def test_every_enabled_adapter_has_a_parser_and_fixture():
    enabled = {n for n, a in ADAPTERS.items() if a.status is AdapterStatus.ENABLED}
    assert enabled == set(FIXTURES)


def test_scanrunner_is_enabled_only_for_the_inspected_version_and_zip_bundles():
    adapter = adapter_for("scanrunner", "application/zip")
    assert adapter.parser == "scanrunner_results_v1"
    assert "1.7.3" in adapter.verified_against
    with pytest.raises(AdapterUnavailable, match="media_type_not_accepted"):
        adapter_for("scanrunner", "application/json")
    assert (
        "Status: **verified" in (ROOT / "docs/integrations/scanrunner.md").read_text()
    )


def test_adapter_lookup_checks_name_and_media_type():
    assert adapter_for("nmap_xml", "application/xml").parser == "nmap_xml"
    with pytest.raises(AdapterUnavailable, match="unknown_adapter"):
        adapter_for("nessus", "application/xml")
    with pytest.raises(AdapterUnavailable, match="media_type_not_accepted"):
        adapter_for("nmap_xml", "application/json")


VALID = {
    "format": "nmap-xml",
    "schema_version": 1,
    "complete": True,
    "input_sha256": "a" * 64,
    "output_sha256": "b" * 64,
    "observations": [
        {
            "observation_id": "192.0.2.1-tcp-443",
            "asset": "192.0.2.1",
            "protocol": "tcp",
            "port": 443,
            "observed_at": "2026-01-15T10:00:00Z",
            "locator": "/nmaprun/host[1]/ports/port[1]",
        }
    ],
}


def observation(**changes):
    return {**VALID, "observations": [{**VALID["observations"][0], **changes}]}


@pytest.mark.parametrize(
    "document",
    [
        observation(asset="192.0.2.01"),
        observation(asset="2001:DB8::1"),
        observation(asset="gateway.example.test"),
        observation(port=True),
        observation(port="443"),
        observation(port=70000),
        observation(protocol="icmp"),
        observation(locator=""),
        observation(observed_at="yesterday"),
        {**VALID, "observations": VALID["observations"] * 2},
        {**VALID, "input_sha256": "zz"},
        {**VALID, "schema_version": 2},
        {**VALID, "complete": "yes"},
        {key: value for key, value in VALID.items() if key != "complete"},
        {key: value for key, value in VALID.items() if key != "output_sha256"},
    ],
)
def test_contract_rejects_untrusted_parser_output(document):
    with pytest.raises(ValidationError):
        ParsedImport.model_validate(document)


def test_contract_accepts_valid_output():
    assert ParsedImport.model_validate(VALID).observations[0].port == 443
