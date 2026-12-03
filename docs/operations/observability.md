# Local observability (M7-08)

## API request logs

The `uvicorn.error.pn_requests` logger emits a JSON object as the message for each HTTP request. It contains the event name, the validated or generated correlation UUID, the response status and elapsed milliseconds. Use the correlation UUID to find matching audit events when authorized. The request log omits paths, query strings, request bodies, cookies, authorization headers and exception messages. Keep Uvicorn's raw access logging disabled as in the API image. Keep proxy logs restricted and omit URL queries, especially OIDC callback parameters.

## Host metrics and alerts

Run the monitor from the checkout as an operator already authorized to manage the Compose project. It uses the same `PN_COMPOSE` source configuration as backups and reads only numeric deployment totals from PostgreSQL. It has no HTTP listener, remote integration or additional credentials.

```sh
python3 -m apps.ops.monitor --backup-dir /mnt/pn-backups
```

The command emits one JSON snapshot on stdout. A healthy snapshot exits 0. An alert exits 1 with the alert names in `alerts`. Invalid arguments exit 2. Run it periodically via a local scheduler and collect that exit status or JSON using your existing host monitoring. Keep its output in an operator-only log.

| Alert | Trigger |
|---|---|
| `stuck_job_queue` | The oldest queued job in a running, unstopped engagement reaches `--queue-max-age` seconds (default 300). |
| `expired_job_lease` | An unreleased lease for a running task expires. |
| `backup_missing`, `backup_unavailable` | No published backup appears, or the destination cannot be read. |
| `backup_invalid` | The latest published backup has a malformed manifest, missing or truncated payload, or an inconsistent publication time or backup ID. |
| `backup_stale` | The latest published backup is at least `--backup-max-age` seconds old (default 86400). |
| `backup_disk_high`, `backup_storage_unavailable` | The backup filesystem reaches 80% utilization or storage usage cannot be read. |
| `database_metrics_unavailable` | The database query fails, times out or returns an invalid metric. |

The remaining totals cover database size and a rolling hour of parser failures, task policy denials, export conflicts, average terminal run lifecycle time, and model tokens, latency and cost. Actual and estimated model costs are reported separately in units of 0.0001 INR. The monitor records backup age and file sizes without rehashing encrypted payloads at each poll. Use the [backup and restore procedure](backup-restore.md) to verify encrypted hashes and perform the restore drill.
