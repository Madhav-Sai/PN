import pytest

from packages.domain.compatibility import POLICIES, classify, is_format_mismatch
from packages.domain.imports import ADAPTERS


def test_every_enabled_adapter_has_a_stated_policy():
    assert set(POLICIES) == set(ADAPTERS)


@pytest.mark.parametrize(
    ("adapter", "output", "level"),
    [
        ("nmap_xml", {"scanner_version": "7.95"}, "tested"),
        ("nmap_xml", {"scanner_version": "7.94"}, "untested"),
        ("nmap_xml", {"scanner_version": "6.40"}, "unsupported"),
        ("nmap_xml", {"scanner_version": "8.0"}, "unsupported"),
        ("nmap_xml", {}, "unsupported"),
        ("scanrunner", {"nmap_versions": ["7.95"]}, "tested"),
        ("scanrunner", {"nmap_versions": ["7.95", "7.80"]}, "untested"),
        ("scanrunner", {"nmap_versions": ["7.95", "6.47"]}, "unsupported"),
        ("scanrunner", {"nmap_versions": []}, "unsupported"),
        ("nessus_v2", {"scanner_version": None}, "untested"),
        ("greenbone_xml", {"scanner_version": "22.4"}, "tested"),
        ("greenbone_xml", {"scanner_version": "22.7"}, "untested"),
        ("greenbone_xml", {"scanner_version": "9.0"}, "unsupported"),
        ("greenbone_xml", {"scanner_version": None}, "untested"),
        ("synthetic_network_v1", {}, "tested"),
    ],
)
def test_compatibility_matrix(adapter, output, level):
    assert classify(adapter, output)[0] == level


def test_wrong_format_is_told_apart_from_a_broken_file():
    assert is_format_mismatch("not_nmap_xml")
    assert is_format_mismatch("not_nessus_v2 at /NessusClientData_v2")
    assert not is_format_mismatch("invalid_xml")
    assert not is_format_mismatch("too_many_elements")
