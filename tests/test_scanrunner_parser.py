import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from apps.parser import scanrunner
from apps.parser.errors import ParseError
from apps.parser.sandbox import Limits, Status, run_parser
from packages.domain.imports import ParsedImport

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "scanrunner" / "1.7.3"
BUNDLE = (ROOT / "scanrunner-results.zip").read_bytes()
RESULTS = ROOT / "results"


def files(**changes):
    contents = {path.name: path.read_bytes() for path in RESULTS.iterdir()}
    contents.update(changes)
    return {name: data for name, data in contents.items() if data is not None}


def encrypted(data):
    """Set the 'encrypted' flag in every local and central header."""
    raw = bytearray(data)
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = raw.find(signature)
        while at != -1:
            raw[at + offset] |= 0x1
            at = raw.find(signature, at + 4)
    return bytes(raw)


def bundle(contents, prefix="results/", mode=0o100644):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in contents.items():
            info = zipfile.ZipInfo(prefix + name, date_time=(2026, 1, 15, 10, 5, 0))
            info.external_attr = mode << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return buffer.getvalue()


def test_fixture_is_pinned_and_parses_in_the_sandbox():
    digest = (ROOT / "SHA256SUMS").read_text().split()[0]
    assert hashlib.sha256(BUNDLE).hexdigest() == digest
    first = run_parser("scanrunner_results_v1", BUNDLE, Limits(seconds=10))
    second = run_parser("scanrunner_results_v1", BUNDLE, Limits(seconds=10))
    assert first.status is Status.COMPLETED, first.error
    assert first.output == second.output
    output = first.output
    ParsedImport.model_validate(output)
    expected = json.loads((ROOT / "expected.json").read_text())
    assert {
        key: output[key] for key in ("format", "complete", "scanner_version")
    } == expected["summary"]
    assert output["run"]["outcomes"] == expected["outcomes"]
    assert [h["address"] for h in output["hosts"]] == expected["hosts"]
    assert [o["observation_id"] for o in output["observations"]] == expected[
        "observations"
    ]


def test_same_results_without_the_top_folder_parse_identically():
    flat = scanrunner.parse(bundle(files(), prefix=""))
    nested = scanrunner.parse(bundle(files()))
    assert flat["observations"] == nested["observations"]
    assert flat["complete"] is nested["complete"] is True


def test_finder_zips_with_macos_metadata_parse_like_plain_ones():
    contents = files()
    forks = {f"__MACOSX/results/._{name}": b"\x00\x05\x16\x07" for name in contents}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in contents.items():
            archive.writestr(f"results/{name}", data)
        for name, data in forks.items():
            archive.writestr(name, data)
    finder = scanrunner.parse(buffer.getvalue())
    plain = scanrunner.parse(bundle(contents))
    assert finder["observations"] == plain["observations"]
    assert finder["complete"] is True


@pytest.mark.parametrize(
    "changes",
    [
        {"unaccounted.txt": b"203.0.113.77\n"},
        {"failed.txt": b"2026-01-15 10:09:00 | 192.0.2.10\n"},
        {
            "192.0.2.10.xml": (RESULTS / "192.0.2.10.xml")
            .read_bytes()
            .replace(b'exit="success"', b'exit="error"')
        },
        # A completed target whose report is missing from the archive.
        {"192.0.2.10.xml": None},
        # No outcome logs at all (a hard-killed run or a partial zip).
        {
            "completed.txt": None,
            "failed.txt": None,
            "not-pingip.txt": None,
            "retried.txt": None,
        },
        # Multi-tab run: a planned target never logged an outcome.
        {"tab-manifest.txt": b"tab_1\t/home/x/results\t192.0.2.10,192.0.2.99\n"},
    ],
)
def test_interrupted_failed_or_unfinished_runs_are_incomplete(changes):
    output = scanrunner.parse(bundle(files(**changes)))
    assert output["complete"] is False
    ParsedImport.model_validate(output)


def test_latest_outcome_wins_like_scanrunner_including_ties():
    later = b"2026-01-15 10:09:00 | 198.51.100.0/30\n"
    output = scanrunner.parse(bundle(files(**{"failed.txt": later})))
    assert output["run"]["failed_targets"] == ["198.51.100.0/30"]
    tie = b"2026-01-15 10:02:40 | 198.51.100.0/30\n"
    output = scanrunner.parse(bundle(files(**{"failed.txt": tie})))
    assert output["run"]["failed_targets"] == [] and output["complete"] is True


def test_host_in_two_reports_keeps_the_newest_observation():
    newer = (
        (RESULTS / "192.0.2.10.xml")
        .read_bytes()
        .replace(b"1768471201", b"1768472000")
        .replace(b'portid="22"', b'portid="2222"')
    )
    output = scanrunner.parse(bundle(files(**{"192.0.2.0_30.xml": newer})))
    ids = [o["observation_id"] for o in output["observations"]]
    assert "192.0.2.10-tcp-2222" in ids and "192.0.2.10-tcp-22" not in ids
    host = next(h for h in output["hosts"] if h["address"] == "192.0.2.10")
    assert host["locator"].startswith("192.0.2.0_30.xml")


def test_ignored_files_and_nested_folders_do_not_matter():
    extra = {
        "nxc-smb-20260115.json": b"[not even json",
        "open-ports-report.html": b"<script>x</script>",
        "192.0.2.10.error.log": b"\xff\xfe",
    }
    output = scanrunner.parse(bundle(files(**extra)))
    assert output["complete"] is True and len(output["observations"]) == 3
    nested = bundle({**files(), "tabs/x.xml": b"<broken"})
    assert scanrunner.parse(nested)["observations"] == output["observations"]


BOMB = b"0" * (scanrunner.MAX_ENTRY_BYTES + 1)


@pytest.mark.parametrize(
    ("data", "rule"),
    [
        (b"not a zip", "not_a_zip_archive"),
        (bundle({}), "empty_archive"),
        (bundle({"completed.txt": b""}), "no_nmap_reports"),
        (bundle(files(), prefix="../"), "unsafe_path"),
        (bundle(files(), prefix="/abs/"), "unsafe_path"),
        (bundle(files(), prefix="C:/"), "unsafe_path"),
        (bundle({"a.xml": b"<x/>"}, mode=0o120777), "special_entry"),
        (encrypted(bundle({"a.xml": b"<x/>"})), "encrypted_entry"),
        (bundle({"a.xml": BOMB}), "entry_too_large"),
        (bundle({"a.xml": b"0" * 1_000_000}), "compression_ratio"),
        (bundle({"evil name;rm.xml": b"<x/>"}), "invalid_report_name"),
        (bundle({"a.xml": b"<!DOCTYPE x [<!ENTITY e 'x'>]><x/>"}), "report_"),
        (
            bundle({**files(), "completed.txt": b"2026-01-15 10:00:00 | $(id)\n"}),
            "invalid_target",
        ),
    ],
)
def test_hostile_archives_are_refused_without_echoing_names(data, rule):
    with pytest.raises(ParseError) as error:
        scanrunner.parse(data)
    message = str(error.value)
    assert message.startswith(rule)
    assert "evil" not in message and "$(id)" not in message and "abs" not in message


def test_entry_count_and_total_size_limits(monkeypatch):
    monkeypatch.setattr(scanrunner, "MAX_ENTRIES", 3)
    with pytest.raises(ParseError, match="too_many_entries"):
        scanrunner.parse(bundle(files()))
    monkeypatch.setattr(scanrunner, "MAX_ENTRIES", 10_000)
    monkeypatch.setattr(scanrunner, "MAX_TOTAL_BYTES", 2_000)
    with pytest.raises(ParseError, match="archive_too_large"):
        scanrunner.parse(bundle(files()))


def test_archives_without_unix_file_types_are_accepted():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files().items():
            info = zipfile.ZipInfo(name)
            info.create_system = 0  # as written on Windows
            archive.writestr(info, data)
    assert scanrunner.parse(buffer.getvalue())["complete"] is True


def test_duplicate_entries_are_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.xml", (RESULTS / "192.0.2.10.xml").read_bytes())
        with pytest.warns(UserWarning):
            archive.writestr("a.xml", b"<x/>")
    with pytest.raises(ParseError, match="duplicate_entry"):
        scanrunner.parse(buffer.getvalue())


def test_truncated_report_is_excluded_and_marks_the_import_incomplete():
    report = (RESULTS / "192.0.2.10.xml").read_bytes()
    cut = report[: report.index(b"<runstats")]
    output = scanrunner.parse(bundle(files(**{"192.0.2.10.xml": cut})))
    ParsedImport.model_validate(output)
    assert output["complete"] is False
    assert output["run"]["invalid_reports"] == ["192.0.2.10.xml"]
    # The cut report is not mistaken for a missing one, and its hosts are excluded.
    assert output["run"]["missing_reports"] == []
    assert "192.0.2.10" not in [h["address"] for h in output["hosts"]]
    only = scanrunner.parse(bundle({"192.0.2.10.xml": cut}))
    assert only["complete"] is False and only["hosts"] == []


def test_resumed_run_with_stale_unaccounted_entries_is_complete():
    stale = b"203.0.113.9\n192.0.2.10\n"
    output = scanrunner.parse(bundle(files(**{"unaccounted.txt": stale})))
    assert output["complete"] is True
    assert output["run"]["unaccounted_targets"] == []
    still_open = scanrunner.parse(
        bundle(files(**{"unaccounted.txt": b"192.0.2.10\n203.0.113.200\n"}))
    )
    assert still_open["complete"] is False
    assert still_open["run"]["unaccounted_targets"] == ["203.0.113.200"]


def test_manifest_targets_with_outcomes_and_ipv6_report_names():
    manifest = b"tab_1\t/home/x/results\t192.0.2.10,198.51.100.0/30,203.0.113.50\n"
    output = scanrunner.parse(bundle(files(**{"tab-manifest.txt": manifest})))
    assert output["complete"] is True and output["run"]["unlogged_targets"] == []
    assert scanrunner._report_name("2001:db8::1") == "2001_db8__1.xml"
    assert scanrunner._report_name("198.51.100.0/30") == "198.51.100.0_30.xml"


def test_report_without_an_outcome_line_or_manifest_entry_is_incomplete():
    """A report the run's logs never mention (a lost log line, or a stray file) cannot
    pass as part of a complete run, but its hosts are still recorded."""
    report = (RESULTS / "192.0.2.10.xml").read_bytes()
    output = scanrunner.parse(bundle(files(**{"192.0.2.77.xml": report})))
    assert output["complete"] is False
    assert output["run"]["unlogged_reports"] == ["192.0.2.77.xml"]
    assert output["hosts"]
    listed = b"tab_1\t/x\t192.0.2.77\n"
    with_manifest = scanrunner.parse(
        bundle(files(**{"192.0.2.77.xml": report, "tab-manifest.txt": listed}))
    )
    # Listed in the manifest but without an outcome: still incomplete, for that reason.
    assert with_manifest["run"]["unlogged_reports"] == []
    assert with_manifest["run"]["unlogged_targets"] == ["192.0.2.77"]
    assert with_manifest["complete"] is False
    assert scanrunner.parse(BUNDLE)["run"]["unlogged_reports"] == []
