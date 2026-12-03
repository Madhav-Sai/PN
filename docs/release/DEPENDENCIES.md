# Dependencies, licenses and known vulnerabilities (M7-01)

Reviewed 2026-12-03 at the commit that adds this file. Re-run `scripts/check-supply-chain.sh` and the image scan below before every release; record new results here.

## What is pinned

| Layer | How it is pinned |
|---|---|
| Python packages | `uv.lock` (exact versions and hashes); `uv sync --locked` in builds |
| Web packages | `apps/web/package-lock.json`; `npm ci` in builds |
| Container base images | Tag and SHA-256 digest in each `Dockerfile` and `compose.yaml` |
| Tooling images | gitleaks 8.30.1 (digest-pinned in `scripts/check-secrets.sh`); grype v0.87.0 for image scans |

## Software bill of materials

The SBOMs are CycloneDX JSON files of runtime dependencies (development tools are excluded):
- `docs/release/sbom/python.cdx.json`: 58 components, from `uv export --format cyclonedx1.5`.
- `docs/release/sbom/web.cdx.json`: 53 components, from `npm sbom --omit=dev --package-lock-only`. Built from the lockfile, so it lists every platform's optional native packages (sharp, Next SWC), not only those installed on one machine; the image installs the Linux musl x64 ones.

`scripts/check-supply-chain.sh` fails if they no longer match the lockfiles.

## Licenses

The full inventory is in `docs/release/licenses.json`. Most components are permissive: MIT (36), BSD (17), Apache-2.0 (10), ISC, PSF and dual-licensed.

These need **owner or legal confirmation** before distribution:

| Component | License | Use here | Obligation if distributed unmodified |
|---|---|---|---|
| psycopg, psycopg-binary, psycopg-pool (Python) | LGPL-3.0-only | Database driver, used unmodified as a library | Keep the notice; allow replacing the library. Satisfied when shipped as a separate package in the image. |
| @img/sharp-libvips (npm, via Next.js) | LGPL-3.0-or-later | Image library, unmodified | As above |
| certifi, orjson (Python) | MPL-2.0 (orjson in part) | Unmodified | File-level: share changes only to MPL files we modify (none) |
| caniuse-lite (npm) | CC-BY-4.0 | Browser data used at build time | Attribution |
| tzdata, httpx2-jsfetch | Not installed in this environment, so not read | — | To check in the image at release |

No GPL or AGPL component was found.

## Known vulnerabilities

| Scope | Tool | Result |
|---|---|---|
| Python runtime dependencies | pip-audit 2.7.3 | None known |
| Web runtime dependencies | npm audit | 0 |
| `python:3.12.14-alpine` base image | grype v0.87.0 | 1 High, 16 Medium, 2 Low |
| `node:24.22.3-alpine` base image | grype | 3 Medium (none fixable) |
| `pgvector/pgvector:pg17` base image (newest published digest) | grype | 3 Critical, 28 High, 73 Medium |

**Decisions:**
- **python 3.12.14, CVE-2025-13836 (High).** The only listed fixes are on Python 3.13.11 and 3.14.1, so moving to 3.13 means a runtime upgrade with its own test cycle. **Open: owner decision before pilot.** The API container is read-only, non-root, with no capabilities; the parser has no network at all.
- **pgvector image: Go standard-library CVEs (1 Critical, 8 High fixable).** All are in `/usr/local/bin/gosu`. Compose runs the database as `user: postgres` from the start, so the image's start-up script never calls `gosu`; it also parses no network input. The binary is present but not executed. **Accepted risk**, re-checked at each release; take a newer digest when the image is rebuilt with a fixed Go. The remaining High and Critical findings are Debian packages without fixes; they are tracked, not actionable.

**Image scan command** (needs network access to the grype database):

Scan an exported archive, so the scanner gets no access to the Docker daemon:

```
docker save <image@digest> -o image.tar
docker run --rm -v "$PWD/image.tar:/image.tar:ro" -v grype-db:/.cache/grype \
  anchore/grype@sha256:7638bec6a2a2b570588bb96e5e9632ef37f5556e92d126eb1a9542a76f71471c \
  docker-archive:/image.tar
```
