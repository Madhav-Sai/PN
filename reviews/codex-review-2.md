# Codex review of backup, restore and scanner imports

- **Reviewed revision** `8fa7b5d` on `claude/magical-tesla-wk928m`
- **Reviewer and date** Codex, 2026-12-03
- **Review branch** `codex/review-2`

| Task | Verdict | Acceptance evidence |
|---|---|---|
| M7-06 | Changes requested | Real `age` tests cover encryption and key custody, and retention is documented. The verifier can still accept a backup with missing payloads. |
| M7-07 | Changes requested | Tests cover fingerprint and object comparisons. The drill can give a clean result when no writes were exercised, and its Compose settings can override the isolated project. A container crash on local staging does not establish a power-loss result on the deployment host. |
| M8-01 | Changes requested | Both sanitized fixture checksums match. Parser tests cover repeat handling and Greenbone completeness. Nessus observations can still be assigned provenance outside the accepted report. Compatibility with real scanner exports remains unverified. |

## Findings

| Severity | Task | File and line | Failure scenario |
|---|---|---|---|
| P1 | M7-06 | [`apps/ops/backup.py:226`](../apps/ops/backup.py#L226) | A partial off-host copy has a manifest with an empty file list. Key-free verification exits 0 even though neither encrypted stream exists. The verifier should require exactly one database stream and one artifact stream, with valid metadata for each. |
| P2 | M7-06 | [`apps/ops/backup.py:207`](../apps/ops/backup.py#L207) | A power interruption after the final rename can leave a visible but incomplete backup on a filesystem that has not persisted the files and directory entries. The process also prunes after reading the new data back, which can succeed from cache. Flush and sync the payloads, manifest and relevant directories before treating the backup as durable. |
| P1 | M7-07 | [`apps/ops/drill.py:91`](../apps/ops/drill.py#L91), [`apps/ops/drill.py:195`](../apps/ops/drill.py#L195) | An operator reuses live Compose arguments in `PN_COMPOSE_FILES`. A second project flag overrides the hard-coded drill project. The initial `down -v` could remove live volumes. I confirmed the project override with `docker compose config` only. |
| P1 | M7-07 | [`apps/ops/drill.py:284`](../apps/ops/drill.py#L284), [`apps/ops/drill.py:316`](../apps/ops/drill.py#L316) | If the writer closes before its first successful insert, the drill accepts a result with zero acknowledged and zero recovered rows. A simulated early-exit writer returned `problems: []`. Treat an early exit or failure to reach the acknowledgement threshold as inconclusive before claiming crash recovery. |
| P2 | M7-07 | [`apps/ops/drill.py:55`](../apps/ops/drill.py#L55), [`apps/ops/drill.py:245`](../apps/ops/drill.py#L245) | The recovery comparison covers `sentinel` tables and objects but omits persisted run checkpoints in `sentinel_graph` and the Alembic revision in `public`. If either is absent or changed, the comparison can still pass with matching stop flags, audit chains and evidence. A stopped run with a missing checkpoint can fail on resume after recovery. |
| P1 | M8-01 | [`apps/parser/nessus_xml.py:85`](../apps/parser/nessus_xml.py#L85), [`apps/parser/nessus_xml.py:100`](../apps/parser/nessus_xml.py#L100) | A synthetic export with a metadata section that also contains `Report` and `ReportHost` elements imports those hosts as if they came from the top-level report. The assigned locator points to the wrong branch and the import can still be marked complete. Bind collector events to the canonical report path and cover both hosts and observations in a regression test. |

## Verification

| Check | Exit | Result |
|---|---:|---|
| `python3 design/verify_blueprint.py` | 0 | Manifest, ordered backlog, checklist parity, pilot gate and JSON verified. |
| `scripts/check.sh` | 0 | 959 passed, including the nine backup tests with `age` 1.2.1 on `PATH`. Python formatting, lint and typing, backlog parity, and web lint and typing passed. |
| `uv run --locked pytest -q tests/test_backup.py tests/test_drill.py tests/test_scanner_report_parsers.py` | 0 | 59 passed. Both scanner fixture checksum manifests passed separately. |
| `scripts/check-db.sh -q` | 125 | Docker storage ran out of space while extracting the pinned database image. |
| Native PostgreSQL 17.12 and pgvector 0.8.0 integration suite | 0 | 209 passed using a fresh disposable database on a local Unix socket and temporary storage. Two schema-reflection warnings for `vector` and `xid8`. |
| `scripts/check-web-ui.sh` | 0 | All 10 Chromium scenarios passed on a temporary copy of the reviewed revision with synthetic fixtures. |
| `scripts/check-secrets.sh` | 125 | Docker storage ran out of space before the scan started in a full clone. |
| Native Gitleaks 8.30.1 with the repository ignore file and synthetic canary | 0 | 145 commits scanned with zero matches. The separate canary produced the expected exit 23. |

## Handoff

M7-04 is the next unfinished staging task in backlog order. Its acceptance requires private staging on the selected host and a synthetic demo on that hardware. The branch already records a local rehearsal, while the deployment host, private identity provider and TLS details are still pending. The current review findings also leave M7-06 and M7-07 open. This checkpoint changes only the review report.
