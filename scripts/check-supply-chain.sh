#!/bin/sh
# Supply-chain check (M7-01): the committed SBOMs match the lockfiles, and no locked
# dependency has a known vulnerability. Needs network access to the package
# registries' advisory data (PyPI, npm). Container image scanning is separate:
# see docs/release/DEPENDENCIES.md for the pinned grype command.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

uv export --locked --no-dev --format cyclonedx1.5 --no-emit-project -o "$tmp/python.cdx.json" >/dev/null 2>&1
# From the lockfile, not node_modules: every platform's optional packages are listed,
# so the result does not depend on the machine that installed them.
(cd apps/web && npm sbom --omit=dev --sbom-format cyclonedx --package-lock-only) >"$tmp/web.cdx.json"
python3 - "$tmp" <<'PY'
import json, sys
def parts(path):
    data = json.load(open(path))
    return sorted((c["name"], c.get("version", "")) for c in data.get("components", []))
for name in ("python", "web"):
    fresh = parts(f"{sys.argv[1]}/{name}.cdx.json")
    committed = parts(f"docs/release/sbom/{name}.cdx.json")
    if fresh != committed:
        sys.exit(f"docs/release/sbom/{name}.cdx.json is out of date; regenerate it")
print("PASS: SBOMs match the lockfiles")
PY

uv run --locked python scripts/license-inventory.py --check

uv export --locked --no-dev --format requirements-txt --no-emit-project --no-hashes >"$tmp/requirements.txt" 2>/dev/null
uvx --from pip-audit==2.7.3 pip-audit -r "$tmp/requirements.txt" --no-deps --disable-pip --progress-spinner off
(cd apps/web && npm audit --omit=dev --audit-level=low)
printf '%s\n' 'PASS: no known vulnerabilities in locked Python and npm dependencies'
