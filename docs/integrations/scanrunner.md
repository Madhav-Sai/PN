# ScanRunner compatibility

Status: **blocked — not inspected.**

The blueprint requires inspecting ScanRunner's real export format before writing an adapter (`design/docs/08-integrations-reporting.md`). A repository named `Madhav-Sai/scanrunner` exists, but this session was not permitted to read it. No CLI flags, output format or field meanings have been assumed.

The `scanrunner` adapter is therefore registered as `blocked` in `packages/domain/imports.py`, and imports through it are refused.

To unblock (M2-07, then M2-08):

1. Grant read access to the ScanRunner repository, or provide one or more sanitized, versioned export samples (documentation addresses only).
2. Record here the ScanRunner version, commit, export command and each output field with its meaning.
3. Add `fixtures/scanrunner/<version>/` with `SHA256SUMS` and `expected.json`, add a standard-library parser in `apps/parser/`, and switch the adapter to `enabled` only after its fixture regression test passes.

Every adapter must emit output that validates against `ParsedImport` (`packages/domain/imports.py`).
