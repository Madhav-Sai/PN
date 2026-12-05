# Logs, metrics and alerts (M7-08)

Everything here stays on the server. Nothing is sent to an external service.

## Logs

The API and the operator tools write **one JSON object per line** to standard error, so `docker compose logs api` shows them. Set the level with `LOG_LEVEL` (default `INFO`).

| Field | Meaning |
|---|---|
| `ts`, `level`, `logger`, `event` | Time (UTC), level, source and what happened |
| `correlation_id` | The request's ID, also returned as the `X-Correlation-ID` response header and stored on audit events, so one request can be traced across logs and the audit trail |
| other fields | Safe metadata, for example `method`, `route`, `status`, `duration_ms` |

Each HTTP request logs `http.request` with the **route template** (`/v1/engagements/{engagement_id}`). It never logs the raw path, query string, headers or body. Uvicorn's own access log is turned off, because it prints raw paths.

**Never logged:**
- any field whose name suggests a secret (password, secret, token, cookie, session, authorization, API key, credential, signature, nonce, verifier) is written as `"[redacted]"`;
- credentials inside ordinary values, which the evidence redactor masks; text it cannot check is written as `"[withheld]"`;
- exception messages, which can carry data; only the exception type is logged;
- evidence, scope, findings and model prompts.

Every value is cut at 500 characters.

The parser container is standard-library only and logs one `parse.job` line per job: the job ID, parser name, status and duration, never input or error text.

Logs are for operations. The audit trail of who did what lives in the database's tamper-evident hash chain, not in these logs.

## Metrics and alerts

`python -m packages.observability.monitor check` reads counts, ages and sums only, never content. It needs the operator's owner database login (`DATABASE_URL_FILE`), like `packages.database.controls`. Run it every 5 minutes from the host:

```
*/5 * * * *  cd /srv/pn-sentinel && docker compose run --rm --no-deps -T \
  -v /etc/pn-sentinel/admin:/run/admin:ro -e DATABASE_URL_FILE=/run/admin/admin-url \
  -v /mnt/pn-backups:/backups:ro -v /var/lib/node_exporter:/textfile \
  -v /etc/pn-sentinel/backup-signing.pub:/run/backup-signing.pub:ro \
  api python -m packages.observability.monitor check \
  --path /artifacts --backups /backups --signer /run/backup-signing.pub \
  --textfile /textfile/pn_sentinel.prom
```

- **`--signer`** (the backup signing key's public half): a backup counts as fresh only when its signature verifies. A backup whose signature fails raises `backup_unverified` (critical): possible tampering, or the wrong key. Without `--signer`, the monitor only checks that a signature file exists. A backup counts only if its signed manifest names its own folder, it has no symbolic links, and every listed file exists at its signed size, so an old signed manifest copied into a new folder does not hide a stopped backup job. **After rotating the signing key,** backups signed with the old key alert until they are pruned. Prune them, or point `--signer` at the new key only once no old backups are inside the retention window.
- **Exit code:** 0 means no alert, 1 means warnings, 2 means critical. Cron mails non-empty output to `MAILTO`, and any local supervisor can act on the code.
- **Logs:** each run writes a `monitor.metrics` line and one `monitor.alert` line per alert.
- **`--textfile`:** atomically writes Prometheus text format (`pn_sentinel_*`, plus `pn_sentinel_alert{name,severity}`), for a local node_exporter and a local Prometheus or Alertmanager if you run them.

| Alert | Severity | Fires when (default) |
|---|---|---|
| `stuck_jobs` | critical | A task lease has expired without release (worker died or hung) |
| `queue_stalled` | warning | A queued task has waited more than 15 minutes |
| `dispatch_stalled` | warning | Queued work has not been dispatched for more than 5 minutes |
| `backup_missing` / `backup_stale` | critical | No complete backup, or the newest is more than 26 hours old |
| `backup_failed` | warning | A failed run left a `.partial-*` directory |
| `backup_unverified` | critical | With `--signer`: a backup's signature does not verify (tampering or the wrong key) |
| `disk_filling` / `disk_full` | warning / critical | A `--path` volume is at 80% / 90% |
| `integrity_failure` | critical | An organization's audit chain does not verify |
| `budget_high` / `budget_exhausted` | warning / critical | An organization has used 80% / 100% of its monthly model budget |
| `unauthorized_attempts` | warning | More than 20 denied actions in 24 hours |
| `import_failures` | warning | More than 10 failed imports in 24 hours |
| `export_conflicts` | warning | A report export needs reconciliation |

Other metrics recorded:
- queued and running tasks;
- quarantined artifacts;
- denied and failed audit events (24 h);
- model requests, input plus output tokens (`model_text_units_24h`), cost and p95 latency (24 h);
- whether the global stop is on.

**Responding:**
- `stuck_jobs`: check that the worker is running. Its expired leases are reclaimed by the worker's recovery step, and the alert then clears.
- `integrity_failure`: treat it as an incident. Stop, preserve the database and backups, and investigate (see the incident steps in `design/docs/13-engineering-hardening.md`).
