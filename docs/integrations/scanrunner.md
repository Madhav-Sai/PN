# ScanRunner compatibility

Status: **verified — ScanRunner 1.7.3** (repository `Madhav-Sai/scanrunner`, commit `6df066e`, inspected read-only on 2026-12-02). PN Sentinel imports ScanRunner *output*; it never runs ScanRunner, Nmap or NetExec.

## What ScanRunner writes (from its source and README)

`python3 scanrunner.py -f targets.txt -o results [nmap arguments]` writes into the output folder:

| File | Meaning | Imported |
|---|---|---|
| `<target>.xml` | Genuine `nmap -oX` output, one file per target (`:` and `/` in the target become `_`; a CIDR target yields one file with many hosts) | Yes — parsed with the hardened Nmap XML parser |
| `<target>.txt` | Nmap normal output (`-oN`) | No (same data as the XML) |
| `completed.txt`, `skipped.txt`, `not-pingip.txt`, `failed.txt` | Append-only outcome logs, one `YYYY-MM-DD HH:MM:SS \| target` line per event | Yes — latest outcome per target, ScanRunner's tie-break order (completed > skipped > no_ping > failed) |
| `unaccounted.txt` | Targets with no recorded outcome (run interrupted); one target per line | Yes — ScanRunner only ever adds to this file, so an entry counts only if the target has no later completed or skipped outcome |
| `tab-manifest.txt` | Multi-tab runs: `tab_N<TAB>folder<TAB>target,target,...` (the folder path is ignored) | Yes — every listed target must have an outcome |
| `rescanned.txt`, `retried.txt` | Run bookkeeping | No |
| `open-ports-inventory.{csv,json}`, `open-ports-report.html` | Derived summaries (`target, host, hostname, owner, environment, port_service, version`) | No — derived from the XML and lossier |
| `<target>.error.log`, `scan-diff.json`, `nxc-<protocol>-<timestamp>.{txt,csv,json}` | Console logs, diffs, NetExec tables | No (NetExec import would be a separate, separately verified adapter) |

## How to import

1. Zip the results folder (with or without the top folder): `cd parent && zip -r results.zip results`.
2. Upload it with content type `application/zip` and run the import with adapter `scanrunner`.

The import is **complete** only when all of these hold:

- outcome logs are present;
- every Nmap XML parsed and recorded a successful end;
- no target's latest outcome is `failed`;
- every target whose latest outcome is completed or skipped has its report (`sanitize_filename(target).xml`, with `:` and `/` replaced by `_`);
- every target in `tab-manifest.txt` has an outcome;
- every report belongs to a target that has an outcome line or is listed in `tab-manifest.txt` (otherwise it is listed under `unlogged_reports`);
- `unaccounted.txt` lists no target that is still open.

A report that ends early or is not well-formed XML, such as an Nmap killed by ScanRunner's skip key, is excluded and listed under `invalid_reports`. Hostile XML constructs and size limits still refuse the whole archive. In every incomplete case, assets are still recorded but the import is marked incomplete, so a partial run cannot pass as a full assessment. A host that appears in several reports keeps its most recent observation. Observation locators name the report file and the XML path, for example `192.0.2.10.xml/nmaprun/host[1]/ports/port[1]`.

## Safety limits (parser runs in the isolated, network-less worker)

At most 10,000 entries, 32 MiB per entry and 128 MiB in total, measured while decompressing; compression ratio at most 200:1; only stored or deflated entries; encrypted entries, links, device files, absolute paths, drive letters, backslashes and `..` are refused; files in subfolders (for example `tabs/`) are ignored. Report names must look like ScanRunner's sanitized target names. Errors name entries by index, never by their untrusted names.

## Re-verification

Fixture: `fixtures/scanrunner/1.7.3/` (synthetic, documentation addresses only; `build_fixture.py` rebuilds the pinned zip). When ScanRunner changes its output layout or log format, inspect the new version, add `fixtures/scanrunner/<version>/`, and update `verified_against` in `packages/domain/imports.py`.
