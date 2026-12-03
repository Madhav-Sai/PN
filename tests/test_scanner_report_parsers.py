"""M8-01: Nessus v2 and Greenbone report parsers, run in the parser sandbox."""

import json
from pathlib import Path

import pytest

from apps.parser.sandbox import Limits, Status, run_parser
from packages.domain.imports import ParsedImport, adapter_for

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = {
    "nessus_v2": ROOT / "fixtures/nessus/v1",
    "greenbone_xml": ROOT / "fixtures/greenbone/v1",
}
FILES = {
    "nessus_v2": "imports/nessus-scan.nessus",
    "greenbone_xml": "imports/greenbone-report.xml",
}
LIMITS = Limits(seconds=10)


def run(parser, data):
    return run_parser(parser, data, LIMITS)


def fixture(parser):
    return (FIXTURES[parser] / FILES[parser]).read_bytes()


@pytest.mark.parametrize("parser", sorted(FIXTURES))
def test_fixtures_parse_deterministically_to_the_expected_inventory(parser):
    data = fixture(parser)
    first, second = run(parser, data), run(parser, data)
    assert first.status is Status.COMPLETED, first.error
    assert first.output == second.output
    output = first.output
    pinned = (FIXTURES[parser] / "SHA256SUMS").read_text().split()[0]
    assert output["input_sha256"] == pinned
    ParsedImport.model_validate(output)

    expected = json.loads((FIXTURES[parser] / "expected.json").read_text())
    for key in ("format", "scanner_version", "started_at", "complete"):
        assert output[key] == expected[key], key
    assert [
        {key: host[key] for key in ("address", "hostnames", "mac", "observed_at")}
        for host in output["hosts"]
    ] == expected["hosts"]
    assert [
        {
            "observation_id": item["observation_id"],
            "state": item["state"],
            "scanner_severity": item["attributes"]["scanner_severity"],
            "cves": item["attributes"]["cves"],
        }
        for item in output["observations"]
    ] == expected["observations"]


@pytest.mark.parametrize("parser", sorted(FIXTURES))
def test_target_copied_free_text_is_never_read(parser):
    data = fixture(parser)
    assert b"CANARY-" in data
    output = run(parser, data).output
    assert "CANARY" not in json.dumps(output)


def test_nessus_items_keep_plugin_identity_scores_and_locators():
    output = run("nessus_v2", fixture("nessus_v2")).output
    by_id = {item["observation_id"]: item for item in output["observations"]}
    tls = by_id["192.0.2.10-tcp-443-900001"]
    assert tls["service"] == {"name": "www"}
    assert tls["locator"] == "/NessusClientData_v2/Report/ReportHost[1]/ReportItem[3]"
    assert tls["attributes"] == {
        "source": "nessus",
        "plugin_id": 900001,
        "plugin_name": "Synthetic TLS Weak Protocol Enabled",
        "plugin_family": "Service detection",
        "scanner_severity": "medium",
        "risk_factor": "Medium",
        "cvss3_base_score": "5.3",
        "cvss_base_score": "5.0",
        "cves": ["CVE-2026-0001", "CVE-2026-0002"],
    }
    # Nessus marks an unconfirmed service name with "?"; the name is kept, the mark not.
    assert by_id["192.0.2.10-udp-161-900002"]["service"] == {"name": "snmp"}
    # A port-0 result belongs to the host, on one ip/0 endpoint.
    general = by_id["192.0.2.10-ip-0-19506"]
    assert (general["protocol"], general["port"], general["state"]) == ("ip", 0, None)
    # The host name attribute is used when host-ip is absent.
    assert "198.51.100.20-tcp-80-900003" in by_id


def test_greenbone_results_keep_nvt_identity_threat_and_quality():
    output = run("greenbone_xml", fixture("greenbone_xml")).output
    by_id = {item["observation_id"]: item for item in output["observations"]}
    tls = by_id["192.0.2.10-tcp-443-1.3.6.1.4.1.25623.1.0.900001"]
    assert tls["locator"] == "/report/results/result[1]"
    assert tls["attributes"] == {
        "source": "greenbone",
        "nvt_oid": "1.3.6.1.4.1.25623.1.0.900001",
        "nvt_name": "Synthetic TLS Weak Protocol Enabled",
        "nvt_family": "SSL and TLS",
        "scanner_severity": "medium",
        "severity_score": "5.3",
        "quality_of_detection": 98,
        "cves": ["CVE-2026-0001"],
    }
    general = by_id["192.0.2.10-ip-0-1.3.6.1.4.1.25623.1.0.105937"]
    assert (general["protocol"], general["port"]) == ("ip", 0)


def nessus(body: str, tags: str = '<tag name="HOST_END">x</tag>') -> bytes:
    return (
        "<NessusClientData_v2><Report name='r'><ReportHost name='192.0.2.1'>"
        f"<HostProperties>{tags}</HostProperties>{body}</ReportHost>"
        "</Report></NessusClientData_v2>"
    ).encode()


def item(**attributes) -> str:
    values = {
        "port": "80",
        "protocol": "tcp",
        "severity": "0",
        "pluginID": "1",
        "pluginName": "n",
        "svc_name": "www",
    }
    values.update(attributes)
    return "<ReportItem " + " ".join(f'{k}="{v}"' for k, v in values.items()) + "/>"


def greenbone(result: str, status: str = "Done") -> bytes:
    return (
        "<report><report><scan_run_status>"
        f"{status}</scan_run_status><results><result>{result}</result></results>"
        "</report></report>"
    ).encode()


def gvm_result(port="80/tcp", host="192.0.2.1", threat="High", oid="1.3.6.1.4.1"):
    return (
        f"<host>{host}</host><port>{port}</port><nvt oid='{oid}'><name>n</name></nvt>"
        f"<threat>{threat}</threat><severity>7.5</severity>"
    )


@pytest.mark.parametrize(
    ("parser", "data", "error"),
    [
        ("nessus_v2", b"<NessusClientData_v2", "invalid_xml"),
        ("nessus_v2", b"<html/>", "not_nessus_v2"),
        ("nessus_v2", b"<NessusClientData_v2/>", "not_nessus_v2"),
        ("nessus_v2", nessus(item(port="70000")), "port_out_of_range"),
        ("nessus_v2", nessus(item(protocol="icmp")), "invalid_protocol"),
        ("nessus_v2", nessus(item(pluginID="x")), "invalid_plugin"),
        ("nessus_v2", nessus(item(severity="9")), "invalid_severity"),
        ("nessus_v2", nessus(item(svc_name="w w")), "invalid_service"),
        ("nessus_v2", nessus(item() + item()), "duplicate_result"),
        (
            "nessus_v2",
            nessus(
                "<ReportItem port='1' protocol='tcp' severity='0' pluginID='1'>"
                "<cve>not-a-cve</cve></ReportItem>"
            ),
            "invalid_cve",
        ),
        (
            "nessus_v2",
            nessus(
                "<ReportItem port='1' protocol='tcp' severity='0' pluginID='1'>"
                "<cvss3_base_score>11</cvss3_base_score></ReportItem>"
            ),
            "invalid_score",
        ),
        (
            "nessus_v2",
            nessus(item(), tags='<tag name="host-ip">nope</tag>'),
            "invalid_address",
        ),
        (
            "nessus_v2",
            nessus(item(), tags='<tag name="host-ip">fe80::1%eth0</tag>'),
            "invalid_address",
        ),
        ("greenbone_xml", b"<report/>", "not_greenbone_xml"),
        ("greenbone_xml", b"<nmaprun/>", "not_greenbone_xml"),
        ("greenbone_xml", greenbone(gvm_result(port="80/xyz")), "invalid_port"),
        ("greenbone_xml", greenbone(gvm_result(port="0/tcp")), "port_out_of_range"),
        (
            "greenbone_xml",
            greenbone(gvm_result(host="example.test")),
            "invalid_address",
        ),
        ("greenbone_xml", greenbone(gvm_result(threat="Spooky")), "invalid_threat"),
        ("greenbone_xml", greenbone(gvm_result(oid="1.2")), "invalid_nvt"),
    ],
)
def test_malformed_reports_are_rejected_without_echoing_input(parser, data, error):
    outcome = run(parser, data)
    assert outcome.status is Status.INVALID_INPUT, outcome
    assert outcome.error.startswith(error), outcome.error
    for fragment in ("nope", "example.test", "Spooky", "not-a-cve", "eth0"):
        assert fragment not in outcome.error


@pytest.mark.parametrize("parser", sorted(FIXTURES))
@pytest.mark.parametrize(
    "prefix",
    [
        '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>',
        '<!DOCTYPE x SYSTEM "http://127.0.0.1:9/x.dtd">',
        "<!DOCTYPE x []>",
        '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>',
    ],
)
def test_any_doctype_is_refused(parser, prefix):
    root = "NessusClientData_v2" if parser == "nessus_v2" else "report"
    outcome = run(parser, f"{prefix}<{root}/>".encode())
    assert outcome.status is Status.INVALID_INPUT
    assert outcome.error == "forbidden_xml_construct"


@pytest.mark.parametrize("parser", sorted(FIXTURES))
def test_depth_and_text_are_bounded(parser):
    root = "NessusClientData_v2" if parser == "nessus_v2" else "report"
    deep = f"<{root}>" + "<a>" * 40 + "</a>" * 40 + f"</{root}>"
    assert run(parser, deep.encode()).error == "too_deep"
    if parser == "nessus_v2":
        long = nessus(
            "<ReportItem port='1' protocol='tcp' severity='0' pluginID='1'>"
            f"<risk_factor>{'x' * 5000}</risk_factor></ReportItem>"
        )
    else:
        long = greenbone(
            gvm_result().replace("<name>n</name>", f"<name>{'x' * 5000}</name>")
        )
    assert run(parser, long).error.startswith("text_too_long")


def test_completeness_follows_the_scanner_record():
    assert run("nessus_v2", nessus(item())).output["complete"] is True
    unfinished = nessus(item(), tags='<tag name="host-ip">192.0.2.1</tag>')
    assert run("nessus_v2", unfinished).output["complete"] is False
    assert run("greenbone_xml", greenbone(gvm_result())).output["complete"] is True
    stopped = greenbone(gvm_result(), status="Stopped")
    assert run("greenbone_xml", stopped).output["complete"] is False


def test_sibling_elements_outside_the_inner_report_are_ignored():
    data = (
        "<report><task><host><ip>192.0.2.99</ip></host></task><report>"
        "<scan_run_status>Done</scan_run_status><results><result>"
        + gvm_result()
        + "</result></results></report></report>"
    ).encode()
    output = run("greenbone_xml", data).output
    assert [host["address"] for host in output["hosts"]] == ["192.0.2.1"]


def test_both_adapters_accept_xml_uploads_only():
    for name in ("nessus_v2", "greenbone_xml"):
        assert adapter_for(name, "application/xml").parser == name
        assert "Not yet checked against a real" in adapter_for(name, "text/xml").notes
