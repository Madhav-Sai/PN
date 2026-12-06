"""Import compatibility matrix (P-09).

Each adapter states which tool versions were tested against fixtures and which it
accepts. The parser reads the version the file states:

* tested     a version a fixture covers: imported normally;
* untested   accepted range, or the format states no version: imported, and the
             attempt and audit event say the version is untested;
* unsupported outside the accepted range, or the file is another tool's format:
             nothing is imported and the evidence stays quarantined, so an analyst
             can choose the right adapter (malformed or truncated files are still
             rejected).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

Level = Literal["tested", "untested", "unsupported"]


@dataclass(frozen=True)
class VersionPolicy:
    tested: frozenset[str]
    accepted_prefixes: tuple[str, ...]
    # Where in the parser output the tool's version is, and what a missing one means.
    field: str = "scanner_version"
    when_missing: Level = "untested"


NMAP = VersionPolicy(frozenset({"7.95"}), ("7.",), when_missing="unsupported")
POLICIES: Mapping[str, VersionPolicy | None] = {
    "synthetic_network_v1": None,  # Our own format: its schema version is the check.
    "nmap_xml": NMAP,
    # ScanRunner's own version is fixed by the format; the Nmap inside it varies.
    "scanrunner": VersionPolicy(
        frozenset({"7.95"}), ("7.",), field="nmap_versions", when_missing="unsupported"
    ),
    # A .nessus export does not state the Nessus version.
    "nessus_v2": VersionPolicy(frozenset(), (), when_missing="untested"),
    "greenbone_xml": VersionPolicy(frozenset({"22.4"}), ("22.",)),
    # Burp versions are year-based (2023.x, 2024.x). No real export has been
    # checked yet, so every version is untested.
    "burp_xml": VersionPolicy(frozenset(), ("20",)),
}
# Parser errors that mean "this is another format", not "this file is broken".
FORMAT_MISMATCH = frozenset(
    {
        "not_nmap_xml",
        "not_nessus_v2",
        "not_greenbone_xml",
        "not_burp_xml",
        "not_a_zip_archive",
    }
)


def is_format_mismatch(error: str) -> bool:
    return error.split(" ", 1)[0].strip() in FORMAT_MISMATCH


def classify(adapter: str, output: Mapping[str, Any]) -> tuple[Level, str]:
    """The level for this file and a short reason naming the version(s)."""
    policy = POLICIES.get(adapter)
    if policy is None:
        return "tested", "versioned format"
    raw = output.get(policy.field)
    versions = (
        [str(v) for v in raw]
        if isinstance(raw, list)
        else ([str(raw)] if raw not in (None, "") else [])
    )
    if not versions:
        return policy.when_missing, "the file states no tool version"
    levels: list[Level] = []
    for version in versions:
        if version in policy.tested:
            levels.append("tested")
        elif version.startswith(policy.accepted_prefixes):
            levels.append("untested")
        else:
            levels.append("unsupported")
    named = ", ".join(sorted(set(versions)))
    if "unsupported" in levels:
        return "unsupported", f"version {named} outside the accepted range"
    if "untested" in levels:
        return "untested", f"version {named} not covered by a fixture"
    return "tested", f"version {named}"
