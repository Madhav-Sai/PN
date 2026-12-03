"""Collect a host-only snapshot and emit local alerts as one JSON record."""

import argparse
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from apps.ops.backup import NAME, BackupError, compose_command, inspect_backup

METRICS_SQL = """
WITH queue AS (
    SELECT count(*) AS depth,
           coalesce(floor(extract(epoch FROM now() - min(t.updated_at))), 0)::bigint AS age
    FROM sentinel.tasks AS t
    JOIN sentinel.runs AS r ON r.id = t.run_id
    JOIN sentinel.engagements AS e ON e.id = t.engagement_id
    WHERE t.state = 'queued' AND r.state = 'running'
      AND NOT e.stop_flag AND e.status NOT IN ('stopped', 'closed')
      AND NOT EXISTS (SELECT 1 FROM sentinel.global_controls WHERE stopped)
),
model AS (
    SELECT coalesce(sum(input_tokens::bigint + output_tokens), 0)::bigint AS tokens,
           coalesce(floor(avg(latency_ms)), 0)::bigint AS avg_latency,
           coalesce(sum(cost_inr) FILTER (WHERE cost_basis = 'actual') * 10000, 0)::bigint AS actual_cost,
           coalesce(sum(cost_inr) FILTER (WHERE cost_basis = 'estimate') * 10000, 0)::bigint AS estimated_cost
    FROM sentinel.model_usage WHERE created_at >= now() - interval '1 hour'
)
SELECT json_build_object(
    'queued_jobs', queue.depth,
    'oldest_queued_seconds', greatest(0, queue.age),
    'expired_leases', (SELECT count(*) FROM sentinel.task_leases AS l
        JOIN sentinel.tasks AS t ON t.id = l.task_id AND t.version = l.task_version
        WHERE l.released_at IS NULL AND l.expires_at <= now() AND t.state = 'running'),
    'parser_failures_1h', (SELECT count(*) FROM sentinel.import_attempts
        WHERE created_at >= now() - interval '1 hour' AND outcome NOT IN ('completed', 'incomplete')),
    'policy_denials_1h', (SELECT count(*) FROM sentinel.task_policy_decisions
        WHERE created_at >= now() - interval '1 hour' AND outcome = 'deny'),
    'export_conflicts_1h', (SELECT count(*) FROM sentinel.export_records
        WHERE updated_at >= now() - interval '1 hour' AND state = 'conflict'),
    'run_lifecycle_avg_seconds_1h', (SELECT coalesce(floor(avg(extract(epoch FROM updated_at - created_at))), 0)::bigint
        FROM sentinel.runs WHERE updated_at >= now() - interval '1 hour'
          AND state IN ('completed', 'failed', 'stopped', 'cancelled')),
    'model_tokens_1h', model.tokens,
    'model_avg_latency_ms_1h', model.avg_latency,
    'model_actual_cost_inr_1e4_1h', model.actual_cost,
    'model_estimated_cost_inr_1e4_1h', model.estimated_cost,
    'database_bytes', pg_database_size(current_database())
) FROM queue CROSS JOIN model;
"""
DATABASE_METRIC_NAMES = (
    "queued_jobs",
    "oldest_queued_seconds",
    "expired_leases",
    "parser_failures_1h",
    "policy_denials_1h",
    "export_conflicts_1h",
    "run_lifecycle_avg_seconds_1h",
    "model_tokens_1h",
    "model_avg_latency_ms_1h",
    "model_actual_cost_inr_1e4_1h",
    "model_estimated_cost_inr_1e4_1h",
    "database_bytes",
)


def database_metrics() -> dict[str, int] | None:
    """Use the existing Compose operator path. Never relay stderr or query output."""
    try:
        result = subprocess.run(
            [
                *compose_command(),
                "exec",
                "-T",
                "db",
                "psql",
                "-XqAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "pn_dev",
                "-d",
                "pn_sentinel",
                "-c",
                "SET statement_timeout = '5s'",
                "-c",
                METRICS_SQL,
            ],
            capture_output=True,
            check=True,
            timeout=15,
        )
        data = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not isinstance(data, dict):
        return None
    metrics: dict[str, int] = {}
    for name in DATABASE_METRIC_NAMES:
        value = data.get(name)
        if type(value) is not int or value < 0:
            return None
        metrics[name] = value
    return metrics


def backup_metrics(
    directory: Path, now: datetime, max_age: int
) -> tuple[dict[str, int], list[str]]:
    try:
        backups = [
            path
            for path in directory.iterdir()
            if NAME.fullmatch(path.name) and path.is_dir() and not path.is_symlink()
        ]
    except FileNotFoundError:
        return {}, ["backup_missing"]
    except OSError:
        return {}, ["backup_unavailable"]

    metrics = {}
    alerts = []
    try:
        disk = shutil.disk_usage(directory)
        if disk.total:
            metrics["backup_disk_percent"] = disk.used * 100 // disk.total
            if metrics["backup_disk_percent"] >= 80:
                alerts.append("backup_disk_high")
    except OSError:
        alerts.append("backup_storage_unavailable")
    if not backups:
        return metrics, [*alerts, "backup_missing"]

    latest = max(backups, key=lambda path: path.name)
    try:
        created = datetime.strptime(latest.name[:16], "%Y%m%dT%H%M%SZ").replace(
            tzinfo=UTC
        )
        manifest = inspect_backup(latest)
        if manifest["id"] != latest.name or (created - now).total_seconds() > 60:
            raise BackupError("published backup identity or clock is inconsistent")
    except (OSError, ValueError, BackupError):
        return metrics, [*alerts, "backup_invalid"]
    age = max(0, int((now - created).total_seconds()))
    metrics["backup_age_seconds"] = age
    if age >= max_age:
        alerts.append("backup_stale")
    return metrics, alerts


def snapshot(
    backup_dir: Path, queue_max_age: int, backup_max_age: int
) -> dict[str, object]:
    data = database_metrics()
    now = datetime.now(UTC)
    metrics, alerts = backup_metrics(backup_dir, now, backup_max_age)
    if data is None:
        alerts.append("database_metrics_unavailable")
    else:
        metrics.update(data)
        if data["oldest_queued_seconds"] >= queue_max_age:
            alerts.append("stuck_job_queue")
        if data["expired_leases"] > 0:
            alerts.append("expired_job_lease")
    return {
        "event": "operations.snapshot",
        "time": now.isoformat(timespec="seconds"),
        "metrics": metrics,
        "alerts": alerts,
    }


def positive_seconds(value: str) -> int:
    seconds = int(value)
    if seconds <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return seconds


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m apps.ops.monitor")
    parser.add_argument("--backup-dir", type=Path, required=True)
    parser.add_argument("--queue-max-age", type=positive_seconds, default=300)
    parser.add_argument("--backup-max-age", type=positive_seconds, default=86400)
    args = parser.parse_args(argv)
    result = snapshot(args.backup_dir, args.queue_max_age, args.backup_max_age)
    print(json.dumps(result, separators=(",", ":")))
    return 1 if result["alerts"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
