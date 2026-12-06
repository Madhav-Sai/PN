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
    "burp_xml": ROOT / "fixtures/burp/v1",
}
FILES = {
    "nessus_v2": "imports/nessus-scan.nessus",
    "greenbone_xml": "imports/greenbone-report.xml",
    "burp_xml": "imports/burp-issues.xml",
}
ROOTS = {
    "nessus_v2": "NessusClientData_v2",
    "greenbone_xml": "report",
    "burp_xml": "issues",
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
        "scanner_port": "443/tcp",
        "risk_factor": "Medium",
        "cvss3_base_score": "5.3",
        "cvss_base_score": "5.0",
        "cves": ["CVE-2026-0001", "CVE-2026-0002"],
    }
    # Nessus marks an unconfirmed service name with "?"; the name is kept, the mark not.
    assert by_id["192.0.2.10-udp-161-900002"]["service"] == {"name": "snmp"}
    # A port-0 result belongs to the host, on one ip/0 endpoint.
    general = by_id["192.0.2.10-ip-0-tcp-19506"]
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
        "scanner_port": "443/tcp",
        "severity_score": "5.3",
        "quality_of_detection": 98,
        "cves": ["CVE-2026-0001"],
    }
    general = by_id["192.0.2.10-ip-0-general.tcp-1.3.6.1.4.1.25623.1.0.105937"]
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


def greenbone(
    result: str, status: str = "Done", count: tuple[int, int] | None = (1, 1)
) -> bytes:
    """One report; `result` may hold several results joined by </result><result>."""
    counts = (
        f"<result_count><full>{count[0]}</full><filtered>{count[1]}</filtered>"
        "</result_count>"
        if count
        else ""
    )
    return (
        f"<report><report><scan_run_status>{status}</scan_run_status>{counts}"
        f"<results><result>{result}</result></results></report></report>"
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
    root = ROOTS[parser]
    outcome = run(parser, f"{prefix}<{root}/>".encode())
    assert outcome.status is Status.INVALID_INPUT
    assert outcome.error == "forbidden_xml_construct"


@pytest.mark.parametrize("parser", sorted(FIXTURES))
def test_depth_and_text_are_bounded(parser):
    root = ROOTS[parser]
    deep = f"<{root}>" + "<a>" * 40 + "</a>" * 40 + f"</{root}>"
    assert run(parser, deep.encode()).error == "too_deep"
    if parser == "nessus_v2":
        long = nessus(
            "<ReportItem port='1' protocol='tcp' severity='0' pluginID='1'>"
            f"<risk_factor>{'x' * 5000}</risk_factor></ReportItem>"
        )
    elif parser == "burp_xml":
        long = burp(burp_issue(name="x" * 5000))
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


@pytest.mark.parametrize(
    "count", [(500, 1), (2, 2), None], ids=["filtered", "paged", "no-counts"]
)
def test_a_filtered_or_paged_greenbone_download_is_incomplete(count):
    # 1 result in the file: filtered from 500, or 2 counted but only 1 row present.
    output = run("greenbone_xml", greenbone(gvm_result(), count=count)).output
    assert output["complete"] is False


def test_repeated_results_are_all_kept_with_stable_ordinals():
    two = gvm_result() + "</result><result>" + gvm_result()
    output = run("greenbone_xml", greenbone(two, count=(2, 2))).output
    ids = [item["observation_id"] for item in output["observations"]]
    assert ids == [
        "192.0.2.1-tcp-80-1.3.6.1.4.1",
        "192.0.2.1-tcp-80-1.3.6.1.4.1~2",
    ]
    assert output["complete"] is True
    repeated = nessus(item() + item())
    ids = [
        o["observation_id"] for o in run("nessus_v2", repeated).output["observations"]
    ]
    assert ids == ["192.0.2.1-tcp-80-1", "192.0.2.1-tcp-80-1~2"]


def test_host_level_results_keep_their_protocol_in_the_id():
    both = (
        gvm_result(port="general/tcp")
        + "</result><result>"
        + gvm_result(port="general/icmp")
    )
    output = run("greenbone_xml", greenbone(both, count=(2, 2))).output
    assert [o["observation_id"] for o in output["observations"]] == [
        "192.0.2.1-ip-0-general.icmp-1.3.6.1.4.1",
        "192.0.2.1-ip-0-general.tcp-1.3.6.1.4.1",
    ]
    assert {(o["protocol"], o["port"]) for o in output["observations"]} == {("ip", 0)}
    nessus_both = nessus(
        item(port="0", protocol="tcp") + item(port="0", protocol="udp")
    )
    ids = [
        o["observation_id"]
        for o in run("nessus_v2", nessus_both).output["observations"]
    ]
    assert ids == ["192.0.2.1-ip-0-tcp-1", "192.0.2.1-ip-0-udp-1"]


def test_long_unused_host_details_do_not_fail_the_import():
    data = (
        "<report><report><scan_run_status>Done</scan_run_status>"
        "<result_count><full>0</full><filtered>0</filtered></result_count>"
        "<host><ip>192.0.2.1</ip>"
        f"<detail><name>Cert</name><value>{'A' * 10000}</value></detail>"
        "<detail><name>hostname</name><value>gw.example.test</value></detail>"
        "</host></report></report>"
    ).encode()
    outcome = run("greenbone_xml", data)
    assert outcome.status is Status.COMPLETED, outcome.error
    assert outcome.output["hosts"][0]["hostnames"] == ["gw.example.test"]
    assert outcome.output["complete"] is True


def test_elements_after_the_inner_report_cannot_add_hosts():
    data = (
        "<report><report><scan_run_status>Done</scan_run_status>"
        "<result_count><full>0</full><filtered>0</filtered></result_count>"
        "</report><delta><host><ip>192.0.2.99</ip></host><results><result>"
        + gvm_result(host="192.0.2.98")
        + "</result></results></delta></report>"
    ).encode()
    output = run("greenbone_xml", data).output
    assert output["hosts"] == [] and output["observations"] == []


def test_the_nessus_collector_keeps_no_target_copied_text():
    from apps.parser import nessus_xml, safe_xml

    collector = nessus_xml.Collector()
    safe_xml.read(fixture("nessus_v2"), collector, "not_nessus_v2")
    kept = repr([(h.tags, h.items) for h in collector.hosts])
    assert "CANARY" not in kept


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


def test_a_real_nmap_file_is_another_format_not_a_broken_one():
    """P-09 review: real Nmap output starts with <!DOCTYPE nmaprun>. The Greenbone
    and Nessus readers call that a format mismatch (stays quarantined), while a
    DOCTYPE on their own root is still refused."""
    from pathlib import Path

    from apps.parser import greenbone_xml, nessus_xml
    from apps.parser.errors import ParseError

    nmap = (
        Path(__file__).resolve().parents[1] / "fixtures/nmap/v1/imports/nmap-scan.xml"
    ).read_bytes()
    assert b"<!DOCTYPE nmaprun>" in nmap
    for module, code in (
        (greenbone_xml, "not_greenbone_xml"),
        (nessus_xml, "not_nessus_v2"),
    ):
        with pytest.raises(ParseError, match=f"^{code}"):
            module.parse(nmap)
    own = b'<?xml version="1.0"?><!DOCTYPE report><report/>'
    with pytest.raises(ParseError, match="forbidden_xml_construct"):
        greenbone_xml.parse(own)
    own = b'<?xml version="1.0"?><!DOCTYPE NessusClientData_v2><NessusClientData_v2/>'
    with pytest.raises(ParseError, match="forbidden_xml_construct"):
        nessus_xml.parse(own)
    hostile = b'<?xml version="1.0"?><!DOCTYPE nmaprun [<!ENTITY x "y">]><nmaprun/>'
    with pytest.raises(ParseError, match="forbidden_xml_construct"):
        greenbone_xml.parse(hostile)


# --- M8-02 Burp Suite ----------------------------------------------------------

BURP_DTD = (
    "<!DOCTYPE issues [<!ELEMENT issues (issue*)>"
    '<!ATTLIST issues burpVersion CDATA "">]>'
)


def burp_issue(
    ip="192.0.2.1",
    url="https://app.example.test",
    kind="5245344",
    severity="Low",
    confidence="Certain",
    name="Issue",
    path="/",
):
    return (
        f"<issue><type>{kind}</type><name>{name}</name>"
        f'<host ip="{ip}">{url}</host><path>{path}</path>'
        f"<severity>{severity}</severity><confidence>{confidence}</confidence></issue>"
    )


def burp(body: str, dtd: str = BURP_DTD, version: str = "2024.11.2") -> bytes:
    return (
        f'<?xml version="1.0"?>{dtd}<issues burpVersion="{version}">{body}</issues>'
    ).encode()


def test_burp_inline_declarations_are_read_but_entities_are_not():
    assert run("burp_xml", burp(burp_issue())).status is Status.COMPLETED
    for dtd in (
        '<!DOCTYPE issues [<!ENTITY e SYSTEM "file:///etc/passwd">]>',
        '<!DOCTYPE issues [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>',
        '<!DOCTYPE issues SYSTEM "http://127.0.0.1:9/x.dtd">',
        '<!DOCTYPE issues [<!NOTATION n SYSTEM "x">]>',
    ):
        outcome = run("burp_xml", burp(burp_issue(), dtd=dtd))
        assert outcome.status is Status.INVALID_INPUT, dtd
        assert outcome.error == "forbidden_xml_construct", dtd


def test_burp_keeps_the_endpoint_and_drops_query_and_session_values():
    output = run(
        "burp_xml",
        burp(
            burp_issue(url="http://app.example.test:8080", path="/a?token=s3cr3t")
            + burp_issue(ip="192.0.2.2", path="/;jsessionid=s3cr3t", kind="1")
        ),
    ).output
    by_asset = {item["asset"]: item for item in output["observations"]}
    first = by_asset["192.0.2.1"]
    assert (first["port"], first["service"]) == (8080, {"name": "http"})
    assert first["attributes"]["path"] == "/a"
    assert "path" not in by_asset["192.0.2.2"]["attributes"]
    assert by_asset["192.0.2.2"]["port"] == 443
    assert "s3cr3t" not in json.dumps(output)
    assert output["hosts"][0]["hostnames"] == ["app.example.test"]


def test_burp_issues_keep_their_source_serial_number():
    output = run("burp_xml", fixture("burp_xml")).output
    serials = sorted(o["attributes"]["source_issue_id"] for o in output["observations"])
    assert serials == [f"900000000000000000{n}" for n in range(1, 6)]
    bad = burp(burp_issue().replace("<type>", "<serialNumber>x1</serialNumber><type>"))
    assert run("burp_xml", bad).error.startswith("invalid_serial_number")


def test_burp_issue_without_an_ip_is_skipped_and_marks_the_import_incomplete():
    output = run("burp_xml", burp(burp_issue() + burp_issue(ip=""))).output
    assert output["complete"] is False
    assert len(output["observations"]) == 1


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (burp(burp_issue(ip="example.test")), "invalid_address"),
        (burp(burp_issue(url="ftp://app.example.test")), "invalid_host_url"),
        (burp(burp_issue(url="https://u:p@app.example.test")), "invalid_host_url"),
        (burp(burp_issue(url="https://app.example.test:99999")), "invalid_host_url"),
        (burp(burp_issue(kind="nope")), "invalid_issue_type"),
        (burp(burp_issue(severity="Spooky")), "invalid_severity"),
        (burp(burp_issue(confidence="Maybe")), "invalid_confidence"),
        (burp("", version="nope"), "invalid_version"),
        (b"<report/>", "not_burp_xml"),
    ],
)
def test_malformed_burp_exports_are_rejected_without_echoing_input(data, error):
    outcome = run("burp_xml", data)
    assert outcome.status is Status.INVALID_INPUT, outcome
    assert outcome.error.startswith(error), outcome.error
    for fragment in ("nope", "example.test", "Spooky", "Maybe", "u:p"):
        assert fragment not in outcome.error


def test_a_burp_file_is_another_format_for_the_other_scanner_readers():
    """Its inline DTD names the Burp root: the Nessus and Greenbone readers call it a
    format mismatch (stays quarantined) without reading the subset."""
    from apps.parser import greenbone_xml, nessus_xml
    from apps.parser.errors import ParseError

    data = fixture("burp_xml")
    from apps.parser import nmap_xml

    # Every other XML reader, Nmap included (review 2026-12-06: Nmap rejected it,
    # so the file could never be imported with the right adapter).
    for module, code in (
        (greenbone_xml, "not_greenbone_xml"),
        (nessus_xml, "not_nessus_v2"),
        (nmap_xml, "not_nmap_xml"),
    ):
        with pytest.raises(ParseError, match=f"^{code}"):
            module.parse(data)
    # Nmap still refuses any other DOCTYPE with a subset outright.
    with pytest.raises(ParseError, match="^forbidden_xml_construct"):
        nmap_xml.parse(b'<!DOCTYPE x [<!ENTITY e "x">]><x/>')
    assert adapter_for("burp_xml", "application/xml").parser == "burp_xml"
    assert "Not yet checked against a real" in adapter_for("burp_xml", "text/xml").notes


@pytest.mark.parametrize(
    "path",
    [
        "/reset/eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl",
        "/files/AKIA" + "Q" * 16,
        "/files/AKIA1234567890ABCDEF",
        "/login/password/Winter2026!",
        "/a%3Fsession%3Dabc",
        "/api/token/abc",
        "/x/550e8400-e29b-41d4-a716-446655440000",
        "/user/jdoe@client.example",
        "/pay/4111111111111111",
        "/emp/123-45-6789",
        "/login/%70asscode",
    ],
)
def test_burp_paths_that_may_carry_secrets_are_dropped(path):
    output = run("burp_xml", burp(burp_issue(path=path))).output
    assert "path" not in output["observations"][0]["attributes"]


@pytest.mark.parametrize(
    ("path", "kept"),
    [
        ("/login", "/login"),
        ("/api/v1/users", "/api/v1/users"),
        ("/a?b=c", "/a"),
        # Percent-encoding is decoded before the checks: kept only once decoded.
        ("/docs%2Dv2", "/docs-v2"),
    ],
)
def test_burp_ordinary_routes_are_kept(path, kept):
    output = run("burp_xml", burp(burp_issue(path=path))).output
    assert output["observations"][0]["attributes"]["path"] == kept
