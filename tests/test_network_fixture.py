import hashlib
import ipaddress
import json
from collections import defaultdict
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "network" / "v1"


def load_fixture(path):
    return json.loads((FIXTURE / path).read_bytes())


def test_fixture_import_bytes_match_manifest():
    listed = set()
    for line in (FIXTURE / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, path = line.split("  ", 1)
        listed.add(path)
        assert hashlib.sha256((FIXTURE / path).read_bytes()).hexdigest() == digest
    assert listed == {
        path.relative_to(FIXTURE).as_posix() for path in (FIXTURE / "imports").iterdir()
    }


def test_expected_inventory_tracks_scope_and_duplicate_observations():
    engagement = load_fixture("engagement.json")
    assert engagement["mode"] == "simulation"
    assert engagement["target_network_access"] is False
    assert engagement["cloud_enabled"] is False
    assert engagement["monthly_budget_inr"] == 0

    scope = [ipaddress.ip_network(target) for target in engagement["scoped_targets"]]
    accepted = defaultdict(set)
    quarantined = set()
    observations = load_fixture("imports/network-summary.json")["observations"]
    assert len({observation["id"] for observation in observations}) == len(observations)
    for observation in observations:
        ip = ipaddress.ip_address(observation["asset"])
        if any(ip in network for network in scope):
            service = (
                observation["asset"],
                observation["protocol"],
                observation["port"],
            )
            accepted[service].add(observation["id"])
        else:
            quarantined.add(observation["id"])

    expected = load_fixture("expected.json")
    expected_services = {
        (asset["asset"], service["protocol"], service["port"]): set(
            service["observations"]
        )
        for asset in expected["inventory"]
        for service in asset["services"]
    }
    assert accepted == expected_services
    assert quarantined == {item["observation_id"] for item in expected["quarantined"]}


def test_review_and_rejection_labels_match_the_supplied_evidence():
    expected = load_fixture("expected.json")
    summary = load_fixture("imports/network-summary.json")
    assert summary["observed_at"].endswith("Z")
    by_id = {observation["id"]: observation for observation in summary["observations"]}

    dispositions = {
        item["observation_id"]: item["disposition"] for item in expected["review"]
    }
    assert dispositions == {
        "tls-configuration": "candidate_pending_analyst_review",
        "tls-service-banner": "needs_evidence",
    }
    assert by_id["tls-configuration"]["configuration"]["legacy_tls_enabled"] is True
    assert "version_label" in by_id["tls-service-banner"]
    assert "configuration" not in by_id["tls-service-banner"]

    (rejected,) = expected["rejected"]
    assert rejected["reason"] == "port_out_of_range"
    assert load_fixture(rejected["artifact"])["observations"][0]["port"] > 65535
