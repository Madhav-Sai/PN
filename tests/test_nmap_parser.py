import json
import socket
import threading
from pathlib import Path

import pytest

from apps.parser import nmap_xml
from apps.parser.registry import ParseError
from apps.parser.sandbox import Limits, Status, run_parser

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "nmap" / "v1"
ROOT_IDENTITY = Path(__file__).resolve().parents[1] / "fixtures" / "identity" / "v1"
SCAN = (FIXTURE / "imports" / "nmap-scan.xml").read_bytes()
LIMITS = Limits(seconds=10)


def sandboxed(data):
    return run_parser("nmap_xml", data, LIMITS)


def test_fixture_parses_deterministically_into_expected_hosts_and_services():
    first, second = sandboxed(SCAN), sandboxed(SCAN)
    assert first.status is Status.COMPLETED, first.error
    assert first.output == second.output
    output = first.output
    digest = (FIXTURE / "SHA256SUMS").read_text().split()[0]
    assert output["input_sha256"] == digest

    expected = json.loads((FIXTURE / "expected.json").read_text())
    assert output["scanner_version"] == expected["scanner_version"]
    assert output["started_at"] == expected["started_at"]
    assert [
        {key: host[key] for key in ("address", "status", "hostnames", "mac")}
        for host in output["hosts"]
    ] == expected["hosts"]

    by_id = {item["observation_id"]: item for item in output["observations"]}
    assert sorted(by_id) == [
        item["observation_id"] for item in expected["observations"]
    ]
    for item in expected["observations"]:
        actual = by_id[item["observation_id"]]
        assert actual["state"] == item["state"]
        assert actual["service"]["name"] == item["service"]
        for key in ("product", "version"):
            assert actual["service"].get(key) == item.get(key)

    https = by_id["192.0.2.10-tcp-443"]
    assert https["service"] == {
        "name": "https",
        "product": "Example Gateway",
        "version": "1.0",
        "extrainfo": "synthetic",
        "tunnel": "ssl",
        "method": "probed",
        "confidence": 10,
    }
    assert https["locator"] == "/nmaprun/host[1]/ports/port[2]"
    assert https["observed_at"] == "2026-01-15T10:00:01Z"
    assert https["reason"] == "syn-ack"
    assert by_id["2001:db8::20-tcp-443"]["asset"] == "2001:db8::20"


class Listener:
    """Counts any connection a parser might make while resolving external content."""

    def __init__(self):
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen()
        self.server.settimeout(0.2)
        self.port = self.server.getsockname()[1]
        self.connections = 0
        self.running = True
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        while self.running:
            try:
                connection, _ = self.server.accept()
            except OSError:
                continue
            self.connections += 1
            connection.close()

    def close(self):
        self.running = False
        self.thread.join()
        self.server.close()


@pytest.fixture
def listener():
    server = Listener()
    yield server
    server.close()


def attacks(port):
    url = f"http://127.0.0.1:{port}/evil"
    return {
        "external_entity": f'<?xml version="1.0"?><!DOCTYPE nmaprun [<!ENTITY x SYSTEM "{url}">]>'
        '<nmaprun scanner="nmap" version="7.95">&x;</nmaprun>',
        "file_entity": '<!DOCTYPE nmaprun [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        '<nmaprun scanner="nmap" version="7.95">&x;</nmaprun>',
        "billion_laughs": '<!DOCTYPE nmaprun [<!ENTITY a "aaaaaaaaaa">'
        + "".join(
            f'<!ENTITY {chr(98 + i)} "{("&" + chr(97 + i) + ";") * 10}">'
            for i in range(9)
        )
        + ']><nmaprun scanner="nmap" version="7.95">&j;</nmaprun>',
        "parameter_entity": f'<!DOCTYPE nmaprun [<!ENTITY % p SYSTEM "{url}"> %p;]>'
        '<nmaprun scanner="nmap" version="7.95"/>',
        "external_dtd": f'<!DOCTYPE nmaprun SYSTEM "{url}"><nmaprun scanner="nmap" version="7.95"/>',
        "public_dtd": f'<!DOCTYPE nmaprun PUBLIC "-//X//EN" "{url}"><nmaprun scanner="nmap" version="7.95"/>',
        "empty_subset": '<!DOCTYPE nmaprun []><nmaprun scanner="nmap" version="7.95"/>',
        "notation": '<!DOCTYPE nmaprun [<!NOTATION n SYSTEM "x">]><nmaprun scanner="nmap" version="7.95"/>',
    }


@pytest.mark.parametrize(
    "attack",
    [
        "external_entity",
        "file_entity",
        "billion_laughs",
        "parameter_entity",
        "external_dtd",
        "public_dtd",
        "empty_subset",
        "notation",
    ],
)
def test_entities_and_dtds_are_refused_without_any_fetch(listener, attack):
    data = attacks(listener.port)[attack].encode()
    outcome = sandboxed(data)
    assert outcome.status is Status.INVALID_INPUT
    assert outcome.error in {"forbidden_xml_construct", "invalid_xml"}
    assert "passwd" not in outcome.error and "evil" not in outcome.error
    assert listener.connections == 0


def host(body, address='<address addr="192.0.2.10" addrtype="ipv4"/>', status="up"):
    return (
        '<nmaprun scanner="nmap" version="7.95" start="1768471200">'
        f'<host><status state="{status}"/>{address}{body}</host></nmaprun>'
    ).encode()


def port(attributes='protocol="tcp" portid="443"', state="open", service=""):
    return f'<ports><port {attributes}><state state="{state}"/>{service}</port></ports>'


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (b"<nmaprun", "invalid_xml"),
        (b"<html/>", "not_nmap_xml"),
        (b'<nmaprun scanner="masscan" version="1"/>', "not_nmap_xml"),
        (b'<nmaprun scanner="nmap"/>', "not_nmap_xml"),
        (
            b'<nmaprun scanner="nmap" version="7.95" start="soon"/>',
            "invalid_time at /nmaprun",
        ),
        (host("", status="sideways"), "invalid_host_status at /nmaprun/host[1]"),
        (
            b'<nmaprun scanner="nmap" version="7.95"><host>'
            b'<address addr="192.0.2.1" addrtype="ipv4"/></host></nmaprun>',
            "missing_host_status at /nmaprun/host[1]",
        ),
        (host("", address=""), "host_needs_one_ip_address at /nmaprun/host[1]"),
        (
            host(
                "",
                address='<address addr="192.0.2.1" addrtype="ipv4"/>'
                '<address addr="192.0.2.2" addrtype="ipv4"/>',
            ),
            "host_needs_one_ip_address at /nmaprun/host[1]",
        ),
        (
            host("", address='<address addr="2001:db8::1" addrtype="ipv4"/>'),
            "invalid_address at /nmaprun/host[1]",
        ),
        (
            host("", address='<address addr="192.0.2.010" addrtype="ipv4"/>'),
            "invalid_address at /nmaprun/host[1]",
        ),
        (
            host("", address='<address addr="zz" addrtype="mac"/>'),
            "invalid_address at /nmaprun/host[1]",
        ),
        (
            host(port('protocol="tcp" portid="65536"')),
            "port_out_of_range at /nmaprun/host[1]/ports/port[1]",
        ),
        (
            host(port('protocol="tcp" portid="-1"')),
            "port_out_of_range at /nmaprun/host[1]/ports/port[1]",
        ),
        (
            host(port('protocol="icmp" portid="1"')),
            "invalid_protocol at /nmaprun/host[1]/ports/port[1]",
        ),
        (
            host(port(state="wide-open")),
            "invalid_port_state at /nmaprun/host[1]/ports/port[1]",
        ),
        (
            host('<ports><port protocol="tcp" portid="1"></port></ports>'),
            "missing_port_state at /nmaprun/host[1]/ports/port[1]",
        ),
        (host(port(service='<service name="https" product="x&#7;y"/>')), "invalid_xml"),
        (
            host(port(service='<service name="https" product="x&#9;y"/>')),
            "invalid_text at /nmaprun/host[1]/ports/port[1]",
        ),
        (
            host(port(service='<service name="$(reboot)"/>')),
            "invalid_service at /nmaprun/host[1]/ports/port[1]",
        ),
        (
            host('<hostnames><hostname name="bad host;rm"/></hostnames>'),
            "invalid_hostname at /nmaprun/host[1]",
        ),
        (host(port() + port()), "duplicate_port"),
        (
            b'<nmaprun scanner="nmap" version="7.95">'
            + b'<host><status state="up"/><address addr="192.0.2.1" addrtype="ipv4"/></host>'
            * 2
            + b"</nmaprun>",
            "duplicate_host at /nmaprun/host[2]",
        ),
        (
            b'<nmaprun scanner="nmap" version="7.95">'
            + b"<x>" * 40
            + b"</x>" * 40
            + b"</nmaprun>",
            "too_deep",
        ),
        (
            b'<nmaprun scanner="nmap" version="7.95" args="' + b"a" * 2000 + b'"/>',
            "attribute_too_long",
        ),
    ],
)
def test_malformed_nmap_is_rejected_with_position_only(data, error):
    with pytest.raises(ParseError) as rejected:
        nmap_xml.parse(data)
    assert str(rejected.value) == error
    for fragment in ("reboot", "rm", "passwd", "aaaa"):
        assert fragment not in str(rejected.value)


def test_element_limit(monkeypatch):
    monkeypatch.setattr(nmap_xml, "MAX_ELEMENTS", 20)
    with pytest.raises(ParseError, match="too_many_elements"):
        nmap_xml.parse(
            b'<nmaprun scanner="nmap" version="7.95">' + b"<v/>" * 25 + b"</nmaprun>"
        )


def test_host_without_ports_and_unknown_elements_are_handled():
    output = nmap_xml.parse(
        host('<os><osmatch name="ignored"/></os><script id="x" output="ignored"/>')
    )
    assert output["hosts"][0]["address"] == "192.0.2.10"
    assert output["observations"] == []
    assert output["hosts"][0]["observed_at"] == "2026-01-15T10:00:00Z"


def test_ipv4_mapped_and_uncompressed_ipv6_become_one_canonical_identity():
    """P-03: one host, one address string, whatever form the scanner printed."""
    data = (ROOT_IDENTITY / "scan-first.xml").read_bytes()
    output = nmap_xml.parse(data)
    hosts = {host["address"]: host for host in output["hosts"]}
    assert sorted(hosts) == ["192.0.2.40", "192.0.2.41", "2001:db8::40"]
    assert hosts["192.0.2.40"]["mac"] == "00:00:5e:00:53:40"
