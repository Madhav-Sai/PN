"""Parser for a zipped ScanRunner results folder (verified against ScanRunner 1.7.3).

ScanRunner (https://github.com/Madhav-Sai/scanrunner) orchestrates Nmap; it does not
change Nmap's output. Its results folder holds one genuine `nmap -oX` file per target
plus append-only outcome logs (`<YYYY-MM-DD HH:MM:SS> | <target>` per line) and, when
a run was interrupted, `unaccounted.txt`. This parser reads only those files:

* every top-level `*.xml` is parsed with the hardened Nmap XML parser;
* the latest outcome per target follows ScanRunner's own rule (latest timestamp wins;
  ties go to completed > skipped > no_ping > failed);
* a report that ends early or is not well-formed XML (an Nmap killed mid-scan, for
  example by ScanRunner's skip key) is excluded and makes the import incomplete;
  hostile XML constructs and size limits still refuse the whole archive;
* the import is complete only if: outcome logs exist; every report parsed and
  recorded a successful end; no target's latest outcome is `failed`; every target
  whose latest outcome is completed or skipped has its report; every target in
  `tab-manifest.txt` has an outcome; every report belongs to a logged or listed
  target; and `unaccounted.txt` lists no target that
  lacks a later completed or skipped outcome (ScanRunner never clears that file).

NetExec tables, inventories, HTML and console logs are ignored. The archive is
untrusted: sizes are measured while decompressing, ratios and entry counts are capped,
and links, encrypted entries, absolute paths and `..` are refused. Errors name an entry
by its index, never by its (untrusted) name or content.
"""

import hashlib
import io
import json
import re
import stat
import zipfile
from datetime import datetime
from typing import Any

from apps.parser import nmap_xml
from apps.parser.errors import ParseError

FORMAT = "scanrunner-results"
SCANNER_VERSION = "1.7.3"
MAX_ENTRIES = 10_000
MAX_ENTRY_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_RATIO = 200
MAX_REPORTS = 4_096
MAX_TARGET = 200
OUTCOME_LOGS = (
    ("completed", "completed.txt"),
    ("skipped", "skipped.txt"),
    ("no_ping", "not-pingip.txt"),
    ("failed", "failed.txt"),
)
PRIORITY = {name: rank for rank, (name, _) in enumerate(OUTCOME_LOGS)}
LOGS = {filename: name for name, filename in OUTCOME_LOGS}
TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/%-]{0,199}")
REPORT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.%-]{0,99}\.xml")
TIME = "%Y-%m-%d %H:%M:%S"


def _fail(rule: str, index: int | None = None) -> ParseError:
    return ParseError(rule if index is None else f"{rule} at entry[{index}]")


class _Budget:
    def __init__(self) -> None:
        self.total = 0

    def read(
        self, archive: zipfile.ZipFile, info: zipfile.ZipInfo, index: int
    ) -> bytes:
        """Decompress with a hard cap; the header's declared size is not trusted."""
        if info.file_size > MAX_ENTRY_BYTES:
            raise _fail("entry_too_large", index)
        if info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
            raise _fail("compression_ratio", index)
        chunks: list[bytes] = []
        size = 0
        with archive.open(info) as stream:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                self.total += len(chunk)
                if size > MAX_ENTRY_BYTES:
                    raise _fail("entry_too_large", index)
                if self.total > MAX_TOTAL_BYTES:
                    raise _fail("archive_too_large")
                if size > MAX_RATIO * max(info.compress_size, 1):
                    raise _fail("compression_ratio", index)
                chunks.append(chunk)
        return b"".join(chunks)


def _entries(archive: zipfile.ZipFile) -> list[tuple[int, str, zipfile.ZipInfo]]:
    """Return (index, top-level name, info) for files, after checking every entry."""
    infos = archive.infolist()
    if not infos:
        raise _fail("empty_archive")
    if len(infos) > MAX_ENTRIES:
        raise _fail("too_many_entries")
    paths: list[tuple[int, list[str], zipfile.ZipInfo]] = []
    for index, info in enumerate(infos):
        name = info.filename
        if info.flag_bits & 0x1:
            raise _fail("encrypted_entry", index)
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise _fail("unsupported_compression", index)
        # Unix-made archives carry a file type; links and devices are refused. Archives
        # from other systems (for example Windows) carry no type bits at all.
        kind = stat.S_IFMT(info.external_attr >> 16)
        if info.create_system == 3 and kind not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise _fail("special_entry", index)
        if (
            "\\" in name
            or name.startswith("/")
            or ":" in name.split("/", 1)[0]
            or "\x00" in name
            or len(name) > 512
        ):
            raise _fail("unsafe_path", index)
        parts = [part for part in name.split("/") if part]
        if not parts or any(part in (".", "..") for part in parts):
            raise _fail("unsafe_path", index)
        if not info.is_dir():
            paths.append((index, parts, info))
    # macOS Finder adds resource forks under __MACOSX/; they are metadata, not reports.
    paths = [entry for entry in paths if entry[1][0] != "__MACOSX"]
    # A zipped folder may carry one common top-level directory; strip it.
    tops = {parts[0] for _, parts, _ in paths if len(parts) > 1}
    if len(tops) == 1 and all(len(parts) > 1 for _, parts, _ in paths):
        paths = [(index, parts[1:], info) for index, parts, info in paths]
    return [(index, parts[0], info) for index, parts, info in paths if len(parts) == 1]


def _log(data: bytes, index: int) -> list[tuple[datetime, str]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _fail("invalid_log", index) from None
    entries = []
    for line in text.splitlines():
        parts = line.strip().split("|")
        if len(parts) < 2 or not parts[-1].strip():
            continue
        target = parts[-1].strip()
        if not TARGET.fullmatch(target):
            raise _fail("invalid_target", index)
        try:
            stamp = datetime.strptime(parts[0].strip(), TIME)
        except ValueError:
            stamp = datetime.min  # ScanRunner counts these as ever logged.
        entries.append((stamp, target))
    return entries


def _targets(data: bytes, index: int) -> list[str]:
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise _fail("invalid_log", index) from None
    targets = sorted({line.strip() for line in lines if line.strip()})
    if not all(TARGET.fullmatch(target) for target in targets):
        raise _fail("invalid_target", index)
    return targets


def _manifest(data: bytes, index: int) -> list[str]:
    """Targets from `tab-manifest.txt` (`tab_N<TAB>folder<TAB>t1,t2,...`)."""
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise _fail("invalid_log", index) from None
    targets: set[str] = set()
    for line in lines:
        fields = line.split("\t")
        if len(fields) < 3:
            continue
        targets.update(part.strip() for part in fields[-1].split(",") if part.strip())
    if not all(TARGET.fullmatch(target) for target in targets):
        raise _fail("invalid_target", index)
    return sorted(targets)


def _report_name(target: str) -> str:
    """ScanRunner's sanitize_filename: ':' and '/' become '_'."""
    return target.replace(":", "_").replace("/", "_") + ".xml"


def parse(data: bytes) -> object:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError):
        raise _fail("not_a_zip_archive") from None
    budget = _Budget()
    reports: list[tuple[str, int, dict[str, Any]]] = []
    logged: dict[str, list[tuple[datetime, str]]] = {}
    unaccounted: list[str] = []
    planned: list[str] = []
    broken: list[str] = []
    seen_names: set[str] = set()
    with archive:
        for index, name, info in _entries(archive):
            if name in seen_names:
                raise _fail("duplicate_entry", index)
            seen_names.add(name)
            try:
                if name.endswith(".xml"):
                    if not REPORT.fullmatch(name):
                        raise _fail("invalid_report_name", index)
                    if len(reports) >= MAX_REPORTS:
                        raise _fail("too_many_reports")
                    report = budget.read(archive, info, index)
                    try:
                        parsed = nmap_xml.parse(report)
                    except ParseError as error:
                        if str(error) == "invalid_xml":
                            broken.append(name)
                            continue
                        raise _fail(f"report_{error}", index) from None
                    assert isinstance(parsed, dict)
                    reports.append((name, index, parsed))
                elif name in LOGS:
                    logged[LOGS[name]] = _log(budget.read(archive, info, index), index)
                elif name == "unaccounted.txt":
                    unaccounted = _targets(budget.read(archive, info, index), index)
                elif name == "tab-manifest.txt":
                    planned = _manifest(budget.read(archive, info, index), index)
            except (zipfile.BadZipFile, EOFError, OSError, RuntimeError):
                raise _fail("corrupt_entry", index) from None
    if not reports and not broken:
        raise _fail("no_nmap_reports")

    # Latest outcome per target, using ScanRunner's own tie-break order.
    best: dict[str, tuple[tuple[datetime, int], str]] = {}
    for outcome, entries in logged.items():
        for stamp, target in entries:
            key = (stamp, -PRIORITY[outcome])
            if target not in best or key > best[target][0]:
                best[target] = (key, outcome)
    outcomes = {target: outcome for target, (_, outcome) in sorted(best.items())}
    failed = sorted(
        target for target, outcome in outcomes.items() if outcome == "failed"
    )

    # A host seen in several reports (say a CIDR and a single-host target) keeps the
    # most recent observation; equal times keep the report that sorts first.
    hosts: dict[str, tuple[str, dict[str, Any], str]] = {}
    for name, _, parsed in sorted(reports, key=lambda item: item[0]):
        for host in parsed["hosts"]:
            current = hosts.get(host["address"])
            if current is None or (host["observed_at"] or "") > (
                current[1]["observed_at"] or ""
            ):
                hosts[host["address"]] = (name, host, parsed["input_sha256"])
    by_report: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for name, _, parsed in reports:
        for item in parsed["observations"]:
            by_report.setdefault((name, item["asset"]), []).append(item)
    observations = []
    host_rows = []
    for address, (name, host, _) in sorted(hosts.items()):
        host_rows.append({**host, "locator": f"{name}{host['locator']}"[:256]})
        for item in by_report.get((name, address), []):
            observations.append({**item, "locator": f"{name}{item['locator']}"[:256]})
    observations.sort(key=lambda item: item["observation_id"])

    present = {name for name, _, _ in reports} | set(broken)
    missing = sorted(
        target
        for target, outcome in outcomes.items()
        if outcome in ("completed", "skipped") and _report_name(target) not in present
    )
    unlogged = sorted(target for target in planned if target not in outcomes)
    # A report whose target has no outcome line and is not in the manifest cannot be
    # tied to the run's bookkeeping (for example a log line was lost).
    known = {_report_name(target) for target in (*outcomes, *planned)}
    orphaned = sorted(name for name in present if name not in known)
    # unaccounted.txt only grows; a target later completed or skipped is accounted for.
    open_targets = sorted(
        target
        for target in unaccounted
        if outcomes.get(target) not in ("completed", "skipped")
    )
    reports_complete = not broken and all(
        parsed["complete"] for _, _, parsed in reports
    )
    body = {
        "format": FORMAT,
        "schema_version": 1,
        "scanner_version": SCANNER_VERSION,
        "nmap_versions": sorted(
            {parsed["scanner_version"] for _, _, parsed in reports}
        ),
        "complete": bool(outcomes)
        and reports_complete
        and not failed
        and not missing
        and not unlogged
        and not orphaned
        and not open_targets,
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "run": {
            "reports": len(reports) + len(broken),
            "reports_complete": reports_complete,
            "outcomes": {
                name: sum(1 for value in outcomes.values() if value == name)
                for name, _ in OUTCOME_LOGS
            },
            "failed_targets": failed[:500],
            "unaccounted_targets": open_targets[:500],
            "missing_reports": missing[:500],
            "unlogged_targets": unlogged[:500],
            "unlogged_reports": orphaned[:500],
            "invalid_reports": sorted(broken)[:500],
            "outcome_logs_present": bool(outcomes),
            "report_sha256": {
                name: parsed["input_sha256"] for name, _, parsed in reports
            },
        },
        "hosts": host_rows,
        "observations": observations,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return {**body, "output_sha256": hashlib.sha256(canonical.encode()).hexdigest()}
