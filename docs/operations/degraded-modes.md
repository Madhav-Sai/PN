# Dependencies and degraded modes (H-01)

PostgreSQL is the only component the product cannot work without. Everything else can fail, and the product keeps doing what it safely can and says plainly what it cannot. There is no silent cloud fallback; cloud providers are disabled in this release.

## Runtime dependencies

| Dependency | Needed for | When it is down | How you see it | Tested by |
|---|---|---|---|---|
| **PostgreSQL** (authoritative state, queue, audit) | Everything | **Fail closed:** every request returns `503 database_unavailable` with `Retry-After`, and nothing is decided or written. Work resumes from committed state when it returns. | `/health/ready` returns 503 (`/health/live` stays 200); `database.unavailable` log lines; monitor exits with an error | `tests/test_degraded.py`; restore and crash drills |
| **Identity provider** (OIDC) | New sign-ins | New sign-ins fail. Existing sessions keep working until they expire, because sessions live in the database. | Sign-in error page; IdP-side logs | auth integration tests |
| **Parser container** (spool) | Evidence imports | Imports return `503 parser unavailable`. The artifact stays **quarantined** and can be retried; it is rejected after three transient failures. Nothing is partly imported. Uploads, review and reports continue. | `parse.job` lines stop; import attempts are recorded | import retry integration tests; staging smoke |
| **Evidence storage** (disk) | Uploads, previews, downloads | At **90%** used (`PN_DISK_PAUSE_PERCENT`, 50–99), uploads, notes, redacted copies and imports are refused with `507 storage_full` before any byte is written. A disk that fills during a write gives the same refusal; the partial file is removed and nothing is recorded. Committed evidence is untouched, and a paused import stays quarantined until space is freed (H-07). | `disk_filling` (80%) and `disk_full` (90%) alerts; `507 storage_full` | `tests/test_object_store.py`, `test_h07_full_storage_...` |
| **Local model** (Ollama, optional) | Triage, suggestions, narrative drafts | **Rule-only mode.** After 3 consecutive failures a circuit breaker stops calling the model for 60 s, then lets one trial request through. Model features answer `409 model_unavailable`. Manual review, scoring, QA, release and export all work. | `/v1/ai/status` shows `mode: rule_only` with the reason; Models page | `test_h01_offline_review_path...`; `tests/test_model_router.py` |
| **Worker / task queue** | Background tasks (runs) | Tasks stay `queued` in the database outbox and are re-dispatched when a worker returns. Workers' housekeeping (`packages.worker.runner.maintain`) reclaims expired leases and re-offers any task whose dispatch was lost, once it is more than 5 minutes old and has no live lease (H-02). **The evidence-to-report path does not need a worker.** | `queue_stalled`, `dispatch_stalled` and `stuck_jobs` alerts | `test_h01_offline...`; lease and stop integration tests |
| **Reporting tool** (SysReptor, optional) | Sending released findings | Export fails safely, recorded per finding. Retrying is idempotent through the export ledger, and the Markdown or HTML export remains available for manual delivery. | Export ledger states; `export_conflicts` alert | export integration tests |
| **Reverse proxy and TLS** (Caddy or production proxy) | Any browser access | No access. Nothing inside is affected. | External monitoring | staging smoke |
| **Backup destination** | Backups | Backup fails and leaves no partial backup marked complete. | `backup_failed`, `backup_stale` alerts | `tests/test_backup.py` |

**The "offline demo"** (H-01 acceptance) is `test_h01_offline_review_path_works_with_the_model_down_and_no_worker`. A model is configured but unreachable, and no worker runs. The test goes through:
- import, finding, CVSS scoring and reviewer confirmation;
- snapshot, QA and release;
- retest;
- a manual note and the report export.

All of it works. The narrative feature answers 409 five times while calling the dead model only three times, and the AI status shows `rule_only`.

## Build and supply dependencies

These are pinned and listed in `docs/release/DEPENDENCIES.md`, with SBOMs in `docs/release/sbom/`:
- Python and npm lockfiles;
- base images pinned by digest;
- tooling images (gitleaks, grype).

Nothing is fetched at runtime. Images are built from lockfiles, and the parser image is standard-library only.

## Not covered yet

- A database that is up but read-only; for example, a full disk on the database volume (H-07).
- A real model's latency and failure profile (H-10, needs hardware).
