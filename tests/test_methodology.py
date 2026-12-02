import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from apps.parser.sandbox import Limits, run_parser
from packages.domain.methodology import (
    AssetFacts,
    Catalog,
    CatalogIntegrityError,
    EvidenceKind,
    PlannedCheck,
    ServiceFacts,
    load_catalog,
    plan,
)

ROOT = Path(__file__).resolve().parents[1]


def test_catalog_checks_have_ids_versions_applicability_and_evidence():
    loaded = load_catalog()
    catalog = loaded.catalog
    assert (catalog.name, catalog.version) == ("pn-network-review", "1.0.0")
    assert len(catalog.checks) == 8
    assert len(loaded.sha256) == 64
    for check in catalog.checks:
        assert check.id and check.version and check.applicability.level
        assert check.required_evidence and all(
            isinstance(kind, EvidenceKind) for kind in check.required_evidence
        )
        assert check.limitations
    # Version-only evidence is never sufficient for advisory or TLS checks.
    for check_id in ("NET-PATCH-001", "NET-TLS-001"):
        assert (
            EvidenceKind.CONFIGURATION_OBSERVATION
            in catalog.check(check_id).required_evidence
        )


def test_modified_catalog_fails_its_pin(tmp_path):
    shutil.copytree(ROOT / "methodologies", tmp_path / "m")
    path = tmp_path / "m" / "network-review" / "1.0.0.json"
    path.write_text(
        path.read_text().replace("Review every open service", "Ignore services")
    )
    with pytest.raises(CatalogIntegrityError):
        load_catalog(root=tmp_path / "m")


BASE = json.loads((ROOT / "methodologies/network-review/1.0.0.json").read_text())


def variant(change):
    document = json.loads(json.dumps(BASE))
    change(document)
    return document


@pytest.mark.parametrize(
    "document",
    [
        variant(lambda d: d["checks"].append(d["checks"][0])),
        variant(lambda d: d["checks"][0].update(required_evidence=[])),
        variant(lambda d: d["checks"][0].update(required_evidence=["model_opinion"])),
        variant(lambda d: d["checks"][0].update(extra="x")),
        variant(lambda d: d["checks"][0].update(id="net-inv-1")),
        variant(lambda d: d["checks"][0].update(version="1.0")),
        variant(lambda d: d["checks"][0]["applicability"].update(ports=[443])),
        variant(lambda d: d["checks"][1]["applicability"].update(ports=[70000])),
        variant(lambda d: d.update(checks=[])),
    ],
)
def test_invalid_catalogs_are_rejected(document):
    with pytest.raises(ValidationError):
        Catalog.model_validate(document)


def facts_from(parser, path):
    output = run_parser(parser, (ROOT / path).read_bytes(), Limits(seconds=10)).output
    assets: dict[str, list[ServiceFacts]] = {}
    for host in output.get("hosts", []):
        assets.setdefault(host["address"], [])
    for item in output["observations"]:
        service = item.get("service") or {}
        assets.setdefault(item["asset"], []).append(
            ServiceFacts(
                protocol=item["protocol"],
                port=item["port"],
                state=item.get("state"),
                name=service.get("name"),
                tunnel=service.get("tunnel"),
                has_version=bool(
                    service.get("version")
                    or (item.get("attributes") or {}).get("version_label")
                ),
            )
        )
    return [AssetFacts(asset, tuple(services)) for asset, services in assets.items()]


def planned(*rows):
    return sorted(
        (PlannedCheck(*row) for row in rows),
        key=lambda p: (p.check_id, p.asset or "", p.protocol or "", p.port or -1),
    )


def test_nmap_fixture_maps_to_reviewed_categories():
    catalog = load_catalog().catalog
    result = plan(
        catalog, facts_from("nmap_xml", "fixtures/nmap/v1/imports/nmap-scan.xml")
    )
    v4, down, outside, v6 = "192.0.2.10", "192.0.2.11", "198.51.100.20", "2001:db8::20"
    assert result == planned(
        ("NET-AUTH-001", v4, "udp", 161),
        ("NET-ENC-001", v4, "udp", 161),
        ("NET-ENC-001", outside, "tcp", 80),
        ("NET-EXP-001", v4, "tcp", 443),
        ("NET-EXP-001", v4, "udp", 161),
        ("NET-EXP-001", outside, "tcp", 80),
        ("NET-EXP-001", v6, "tcp", 443),
        ("NET-INV-001", v4, None, None),
        ("NET-INV-001", down, None, None),
        ("NET-INV-001", outside, None, None),
        ("NET-INV-001", v6, None, None),
        ("NET-MGMT-001", v4, "udp", 161),
        ("NET-PATCH-001", v4, "tcp", 443),
        ("NET-SEG-001", None, None, None),
        ("NET-TLS-001", v4, "tcp", 443),
        ("NET-TLS-001", v6, "tcp", 443),
    )
    # The closed SSH port is not treated as exposed management access.
    assert not any(p.port == 22 for p in result)


def test_synthetic_fixture_maps_tls_review_to_the_https_services():
    catalog = load_catalog().catalog
    result = plan(
        catalog,
        facts_from(
            "synthetic_network_v1", "fixtures/network/v1/imports/network-summary.json"
        ),
    )
    tls = [(p.asset, p.port) for p in result if p.check_id == "NET-TLS-001"]
    assert tls == [("192.0.2.10", 443), ("198.51.100.20", 443), ("2001:db8::20", 443)]
    # Only the banner observation carries a version label.
    assert [(p.asset, p.port) for p in result if p.check_id == "NET-PATCH-001"] == [
        ("192.0.2.10", 443)
    ]


def test_planning_is_deterministic():
    catalog = load_catalog().catalog
    facts = facts_from("nmap_xml", "fixtures/nmap/v1/imports/nmap-scan.xml")
    assert plan(catalog, facts) == plan(catalog, list(reversed(facts)))


def test_every_check_maps_to_a_registered_review_task():
    from packages.domain.methodology import review_task_type
    from packages.domain.runs import TASK_TYPES

    catalog = load_catalog().catalog
    mapping = {check.id: review_task_type(check) for check in catalog.checks}
    assert set(mapping.values()) <= TASK_TYPES
    assert mapping == {
        "NET-INV-001": "review_inventory",
        "NET-EXP-001": "review_inventory",
        "NET-MGMT-001": "review_inventory",
        "NET-ENC-001": "review_inventory",
        "NET-TLS-001": "review_configuration_evidence",
        "NET-PATCH-001": "review_advisory_applicability",
        "NET-AUTH-001": "review_configuration_evidence",
        "NET-SEG-001": "request_analyst_evidence",
    }
