"""Regenerate or check docs/release/licenses.json from the SBOMs (H-14).

    uv run --locked python scripts/license-inventory.py          write the inventory
    uv run --locked python scripts/license-inventory.py --check  fail if stale or risky

Every component in docs/release/sbom/{python,web}.cdx.json gets one entry: Python
licenses from the installed package metadata, npm licenses from the lockfile. The
check fails if the committed inventory differs, or if any license is copyleft,
attribution-required or unknown without being listed in REVIEWED below, which
mirrors the owner-or-legal table in docs/release/DEPENDENCIES.md.
"""

import json
import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "docs/release/licenses.json"
PERMISSIVE = re.compile(
    r"^(MIT|ISC|BSD|0BSD|Apache|PSF|Python|Unlicense|BlueOak|CC0|Zlib|"
    r"Apache-2\.0|BSD-[23]-Clause)",
    re.IGNORECASE,
)
# Reviewed in DEPENDENCIES.md (owner or legal confirms before distribution).
REVIEWED = {
    "psycopg",
    "psycopg-binary",
    "psycopg-pool",
    "certifi",
    "orjson",
    "caniuse-lite",
}
# The sharp image library's platform builds (libvips, and the Windows and wasm
# packages that bundle it) are LGPL-3.0-or-later: the reviewed sharp row.
REVIEWED_PREFIXES = ("@img/sharp-",)
# Platform-only Python packages (not installed on Linux), licenses from PyPI metadata,
# checked 2026-12-04: tzdata (win32 only), httpx2-jsfetch (emscripten only).
NOT_INSTALLED = {"tzdata": "Apache-2.0", "httpx2-jsfetch": "BSD-3-Clause"}


def _python_license(name: str) -> str:
    try:
        meta = metadata.metadata(name)
    except metadata.PackageNotFoundError:
        return NOT_INSTALLED.get(name, "UNKNOWN (not installed)")
    expression = meta.get("License-Expression")
    if expression:
        return expression.strip()
    classifiers = [
        c.split("::")[-1].strip()
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    if classifiers:
        return " OR ".join(sorted(set(classifiers)))
    text = (meta.get("License") or "").strip().splitlines()
    return text[0][:80] if text and text[0] else "UNKNOWN"


def _npm_licenses() -> dict[str, str]:
    lock = json.loads((ROOT / "apps/web/package-lock.json").read_text())
    found: dict[str, str] = {}
    for path, entry in lock.get("packages", {}).items():
        if not path:
            continue
        name = path.split("node_modules/")[-1]
        license_value = entry.get("license")
        if isinstance(license_value, dict):
            license_value = license_value.get("type")
        found[f"{name}@{entry.get('version')}"] = license_value or "UNKNOWN"
    return found


def components(ecosystem: str) -> list[tuple[str, str]]:
    document = json.loads(
        (ROOT / f"docs/release/sbom/{ecosystem}.cdx.json").read_text()
    )
    return sorted(
        (c["name"], c.get("version", "")) for c in document.get("components", [])
    )


def build() -> list[dict[str, str]]:
    npm = _npm_licenses()
    items = [
        {
            "ecosystem": "pypi",
            "name": name,
            "version": version,
            "license": _python_license(name),
        }
        for name, version in components("python")
    ] + [
        {
            "ecosystem": "npm",
            "name": name,
            "version": version,
            "license": npm.get(f"{name}@{version}", "UNKNOWN"),
        }
        for name, version in components("web")
    ]
    return sorted(items, key=lambda i: (i["ecosystem"], i["name"], i["version"]))


def risky(items: list[dict[str, str]]) -> list[str]:
    problems = []
    for item in items:
        license_value = item["license"]
        if PERMISSIVE.match(license_value) and not re.search(
            r"GPL|MPL|CC-BY|EPL|CDDL", license_value
        ):
            continue
        if item["name"] in REVIEWED or item["name"].startswith(REVIEWED_PREFIXES):
            continue
        problems.append(
            f"{item['ecosystem']} {item['name']} {item['version']}: {license_value}"
        )
    return problems


def main(argv: list[str]) -> int:
    items = build()
    if "--check" not in argv:
        INVENTORY.write_text(json.dumps(items, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {len(items)} entries")
        return 0
    committed = json.loads(INVENTORY.read_text())
    status = 0
    if committed != items:
        print(
            "FAIL: docs/release/licenses.json is out of date; run the script to regenerate it"
        )
        status = 1
    for problem in risky(items):
        print(f"FAIL: unreviewed license: {problem}")
        status = 1
    if status == 0:
        print(
            f"PASS: {len(items)} components inventoried; non-permissive ones are reviewed"
        )
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
