import copy
import json
from collections import defaultdict
from pathlib import Path

import pytest

from apps.parser.sandbox import Limits, Status, run_parser

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "network" / "v1"
LIMITS = Limits(seconds=10)
SUMMARY = (FIXTURE / "imports" / "network-summary.json").read_bytes()


def parse(data: bytes):
    return run_parser("synthetic_network_v1", data, LIMITS)


def manifest():
    lines = (FIXTURE / "SHA256SUMS").read_text("ascii").splitlines()
    return {path: digest for digest, path in (line.split("  ", 1) for line in lines)}


def test_fixture_import_is_byte_identical_across_repeated_runs():
    first, second, third = parse(SUMMARY), parse(SUMMARY), parse(SUMMARY)
    assert first.status is Status.COMPLETED
    assert first.version == "1"
    assert first.output == second.output == third.output
    assert json.dumps(first.output, sort_keys=True) == json.dumps(
        third.output, sort_keys=True
    )
    assert first.output["input_sha256"] == manifest()["imports/network-summary.json"]
    assert len(first.output["output_sha256"]) == 64


def test_fixture_output_matches_expected_inventory_and_keeps_every_observation():
    output = parse(SUMMARY).output
    expected = json.loads((FIXTURE / "expected.json").read_text())
    services = defaultdict(set)
    for item in output["observations"]:
        services[(item["asset"], item["protocol"], item["port"])].add(
            item["observation_id"]
        )
    for asset in expected["inventory"]:
        for service in asset["services"]:
            key = (asset["asset"], service["protocol"], service["port"])
            assert services[key] == set(service["observations"])
    # Scope filtering is a later, separate step; the parser keeps the record.
    quarantined = {item["observation_id"] for item in expected["quarantined"]}
    assert quarantined <= {item["observation_id"] for item in output["observations"]}

    by_id = {item["observation_id"]: item for item in output["observations"]}
    assert by_id["tls-configuration"]["attributes"] == {
        "configuration": {"legacy_tls_enabled": True}
    }
    assert by_id["tls-service-banner"]["attributes"] == {
        "version_label": "Example Gateway 1.0"
    }
    assert by_id["ipv6-service"]["attributes"] == {}
    assert by_id["tls-configuration"]["locator"] == "/observations/0"
    assert all(item["observed_at"] == "2026-01-15T10:00:00Z" for item in by_id.values())
    assert [item["observation_id"] for item in output["observations"]] == sorted(by_id)


def test_fixture_invalid_port_artifact_is_rejected():
    outcome = parse((FIXTURE / "imports" / "invalid-port.json").read_bytes())
    assert outcome.status is Status.INVALID_INPUT
    assert outcome.error == "port_out_of_range at observations[0]"
    assert outcome.output is None


def mutate(change):
    document = json.loads(SUMMARY)
    change(document)
    return json.dumps(document).encode()


def first(field, value):
    def change(document):
        document["observations"][0][field] = value

    return change


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (b"{not json", "invalid_json"),
        (b"\xff\xfe", "invalid_json"),
        (b"[" * 50000, "invalid_json"),
        (b"[]", "invalid_document"),
        (mutate(lambda d: d.update(extra=1)), "invalid_document"),
        (mutate(lambda d: d.update(schema_version=2)), "unsupported_schema_version"),
        (mutate(lambda d: d.update(schema_version=True)), "unsupported_schema_version"),
        (mutate(lambda d: d.update(source="nmap")), "unsupported_source"),
        (
            mutate(lambda d: d.update(observed_at="2026-02-30T10:00:00Z")),
            "invalid_observed_at",
        ),
        (
            mutate(lambda d: d.update(observed_at="2026-01-15T10:00:00+05:30")),
            "invalid_observed_at",
        ),
        (mutate(lambda d: d.update(observations={})), "invalid_observations"),
        (
            mutate(lambda d: d.update(observations=d["observations"] * 2501)),
            "invalid_observations",
        ),
        (mutate(first("shell", "rm -rf /")), "unknown_field at observations[0]"),
        (
            mutate(lambda d: d["observations"][0].pop("port")),
            "missing_field at observations[0]",
        ),
        (mutate(first("port", True)), "invalid_port at observations[0]"),
        (mutate(first("port", "443")), "invalid_port at observations[0]"),
        (mutate(first("port", -1)), "port_out_of_range at observations[0]"),
        (mutate(first("protocol", "icmp")), "invalid_protocol at observations[0]"),
        (
            mutate(first("asset", "gateway.example.test")),
            "invalid_asset at observations[0]",
        ),
        (
            mutate(first("asset", "::ffff:192.0.2.10")),
            "invalid_asset at observations[0]",
        ),
        (mutate(first("asset", "0300.0.2.10")), "invalid_asset at observations[0]"),
        (
            mutate(first("id", "<script>alert(1)</script>")),
            "invalid_observation_id at observations[0]",
        ),
        (mutate(first("service", "https; DROP")), "invalid_service at observations[0]"),
        (
            mutate(first("configuration", {"run": True})),
            "invalid_configuration at observations[0]",
        ),
        (
            mutate(first("configuration", {"legacy_tls_enabled": 1})),
            "invalid_configuration at observations[0]",
        ),
        (
            mutate(first("version_label", "x\u0000y")),
            "invalid_version_label at observations[0]",
        ),
        (mutate(first("id", "ipv6-service")), "duplicate_observation_id"),
    ],
)
def test_malformed_input_rejects_the_whole_artifact_without_echoing_it(data, error):
    outcome = parse(data)
    assert outcome.status is Status.INVALID_INPUT
    assert outcome.error == error
    assert outcome.output is None
    for fragment in ("rm -rf", "<script>", "DROP", "gateway.example.test"):
        assert fragment not in outcome.error


def test_ipv6_assets_are_canonicalized():
    document = json.loads(SUMMARY)
    document["observations"][2]["asset"] = "2001:DB8:0:0:0:0:0:20"
    outcome = parse(json.dumps(document).encode())
    by_id = {item["observation_id"]: item for item in outcome.output["observations"]}
    assert by_id["ipv6-service"]["asset"] == "2001:db8::20"


def test_input_bytes_are_not_modified():
    original = copy.copy(SUMMARY)
    parse(SUMMARY)
    assert SUMMARY == original
    assert (FIXTURE / "imports" / "network-summary.json").read_bytes() == original
