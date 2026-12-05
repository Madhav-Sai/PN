"""Operational metrics and alerts (M7-08). Run by the operator, from cron:

    python -m packages.observability.monitor check \
        [--path /artifacts --path /var/lib/postgresql] [--backups /mnt/pn-backups] \
        [--textfile /var/lib/node_exporter/pn_sentinel.prom]

Connects with DATABASE_URL_FILE, which must be the operator's owner login: metrics
span every tenant, which the runtime login cannot see. Only counts, ages and sums
are read: no names, scope, evidence or findings. Each run logs one `monitor.metrics`
line and one `monitor.alert` line per firing alert (JSON, see logs.py), optionally
writes a Prometheus text file for a local collector, and exits 0 (no alert), 1
(warnings) or 2 (critical), so cron mail or any local supervisor can act on it.
Nothing is sent anywhere by this command.
"""

import argparse
import json
import logging
import os
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from packages.database.audit import verify_chain
from packages.database.connection import database_url
from packages.observability.logs import configure_logging

log = logging.getLogger("pn.monitor")
BACKUP_NAME_LENGTH = 25  # 20261203T171838Z-187c7f4a


@dataclass(frozen=True)
class Thresholds:
    queue_age_seconds: float = 900
    outbox_age_seconds: float = 300
    backup_age_hours: float = 26  # Daily backups, with two hours' slack.
    disk_warning: float = 80
    disk_critical: float = 90
    budget_warning: float = 0.8
    policy_denials_24h: float = 20
    import_failures_24h: float = 10


@dataclass(frozen=True)
class Alert:
    name: str
    severity: str  # warning or critical
    detail: str


@dataclass
class Report:
    metrics: dict[str, float] = field(default_factory=dict)
    alerts: list[Alert] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        if any(a.severity == "critical" for a in self.alerts):
            return 2
        return 1 if self.alerts else 0


DATABASE_METRICS = {
    "tasks_queued": "SELECT count(*) FROM sentinel.tasks WHERE state = 'queued'",
    "task_queue_oldest_seconds": """
        SELECT coalesce(max(extract(epoch FROM now() - updated_at)), 0)
        FROM sentinel.tasks WHERE state = 'queued'""",
    "tasks_running": "SELECT count(*) FROM sentinel.tasks WHERE state = 'running'",
    # A live lease past its expiry: the worker died or hung without releasing it.
    "leases_expired_unreleased": """
        SELECT count(*) FROM sentinel.task_leases
        WHERE released_at IS NULL AND expires_at < now()""",
    "outbox_undispatched_oldest_seconds": """
        SELECT coalesce(max(extract(epoch FROM now() - created_at)), 0)
        FROM sentinel.job_outbox WHERE dispatched_at IS NULL""",
    "import_failures_24h": """
        SELECT count(*) FROM sentinel.import_attempts
        WHERE outcome NOT IN ('completed', 'incomplete')
          AND created_at > now() - interval '24 hours'""",
    "policy_denials_24h": """
        SELECT count(*) FROM sentinel.audit_events
        WHERE outcome = 'denied' AND event_time > now() - interval '24 hours'""",
    "audit_failures_24h": """
        SELECT count(*) FROM sentinel.audit_events
        WHERE outcome = 'failed' AND event_time > now() - interval '24 hours'""",
    "export_conflicts": """
        SELECT count(*) FROM sentinel.export_records WHERE state = 'conflict'""",
    "model_requests_24h": """
        SELECT count(*) FROM sentinel.model_usage
        WHERE created_at > now() - interval '24 hours'""",
    # Input plus output tokens; not called "tokens" so log scrubbing keeps it.
    "model_text_units_24h": """
        SELECT coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)), 0)
        FROM sentinel.model_usage WHERE created_at > now() - interval '24 hours'""",
    "model_cost_inr_24h": """
        SELECT coalesce(sum(cost_inr), 0) FROM sentinel.model_usage
        WHERE created_at > now() - interval '24 hours'""",
    "model_latency_p95_ms_24h": """
        SELECT coalesce(percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms), 0)
        FROM sentinel.model_usage WHERE created_at > now() - interval '24 hours'""",
    # Highest share of any organization's monthly budget used or held (budget.py).
    "budget_used_ratio_max": """
        SELECT coalesce(max(used / nullif(b.monthly_limit_inr, 0)), 0) FROM (
          SELECT org_id,
                 coalesce(sum(actual_inr) FILTER (WHERE state = 'committed'), 0)
               + coalesce(sum(amount_inr) FILTER (
                   WHERE state = 'reserved' AND expires_at > clock_timestamp()), 0)
                 AS used
          FROM sentinel.budget_reservations
          WHERE created_at >= date_trunc('month', now())
          GROUP BY org_id) spend
        JOIN sentinel.org_budgets b USING (org_id)""",
    "global_stop_active": """
        SELECT coalesce(bool_or(stopped), true)::int FROM sentinel.global_controls""",
    # Closed longer than the organization's retention, with no executed deletion.
    "engagements_past_retention": """
        SELECT count(*) FROM sentinel.engagements AS e
        JOIN sentinel.organizations AS o ON o.id = e.org_id
        WHERE e.status = 'closed' AND o.retention_days IS NOT NULL
          AND e.closed_at < now() - make_interval(days => o.retention_days)""",
    "artifacts_quarantined": """
        SELECT count(*) FROM sentinel.artifacts WHERE state = 'quarantined'""",
}


def database_metrics(connection: Connection) -> dict[str, float]:
    metrics = {
        name: float(connection.execute(text(sql)).scalar_one() or 0)
        for name, sql in DATABASE_METRICS.items()
    }
    orgs = connection.execute(
        text("SELECT DISTINCT org_id FROM sentinel.audit_events")
    ).scalars()
    metrics["audit_chains_broken"] = float(
        sum(not verify_chain(connection, org).intact for org in orgs)
    )
    return metrics


def disk_metrics(paths: Sequence[Path]) -> dict[str, float]:
    metrics: dict[str, float] = {}
    for index, path in enumerate(paths):
        usage = shutil.disk_usage(path)
        metrics[f"disk_used_percent[{index}]"] = round(
            100 * usage.used / usage.total, 1
        )
    return metrics


def _signed_and_whole(entry: Path, signer: Path) -> bool:
    """S-13 (and its review): the signature verifies, the signed manifest names this
    very folder (so an old manifest copied into a new folder does not count), no
    part is a symbolic link, and every listed encrypted file exists at its signed
    size. Hashes are left to `backup verify` and the restore drill."""
    from apps.ops.backup import BackupError, check_signature

    if entry.is_symlink() or any(
        (entry / name).is_symlink() for name in ("manifest.json", "manifest.sig")
    ):
        return False
    try:
        check_signature(entry, signer)
        manifest = json.loads((entry / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("id") != entry.name:
            return False
        for listed in manifest.get("files") or []:
            path = entry / str(listed["file"])
            if path.is_symlink() or not path.is_file():
                return False
            if path.stat().st_size != int(listed["encrypted_bytes"]):
                return False
        return bool(manifest.get("files"))
    except (BackupError, OSError, ValueError, KeyError, TypeError):
        return False


def backup_metrics(
    directory: Path, now: datetime, signer: Path | None = None
) -> dict[str, float]:
    """Age of the newest complete backup, and failed runs left behind.

    With `signer` (the signing key's public half), a backup counts only if its
    manifest signature verifies; one that does not is counted as unverified and
    raises an alert (S-13). Without it, a signature file must merely exist."""
    newest = None
    failed = 0
    unverified = 0
    for entry in directory.iterdir() if directory.is_dir() else ():
        name = entry.name
        if name.startswith(".partial-"):
            failed += 1
            continue
        # Only signed backups count: an unsigned directory must not silence the alert.
        if len(name) != BACKUP_NAME_LENGTH or not all(
            (entry / f).is_file() for f in ("manifest.json", "manifest.sig")
        ):
            continue
        try:
            moment = datetime.strptime(name[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        except ValueError:
            continue
        if signer is not None and not _signed_and_whole(entry, signer):
            unverified += 1
            continue
        newest = moment if newest is None or moment > newest else newest
    age = (now - newest).total_seconds() / 3600 if newest else -1.0
    metrics = {"backup_newest_age_hours": round(age, 2), "backup_partial_runs": failed}
    if signer is not None:
        metrics["backup_unverified"] = unverified
    return metrics


def evaluate(metrics: Mapping[str, float], limits: Thresholds) -> list[Alert]:
    alerts: list[Alert] = []

    def fire(name: str, severity: str, detail: str) -> None:
        alerts.append(Alert(name, severity, detail))

    if metrics.get("leases_expired_unreleased", 0) > 0:
        fire(
            "stuck_jobs",
            "critical",
            f"{int(metrics['leases_expired_unreleased'])} task lease(s) expired "
            "without release: a worker died or hung",
        )
    if metrics.get("task_queue_oldest_seconds", 0) > limits.queue_age_seconds:
        fire("queue_stalled", "warning", "a queued task has waited too long")
    if metrics.get("outbox_undispatched_oldest_seconds", 0) > limits.outbox_age_seconds:
        fire("dispatch_stalled", "warning", "queued work is not being dispatched")
    if "backup_newest_age_hours" in metrics:
        age = metrics["backup_newest_age_hours"]
        if age < 0:
            fire("backup_missing", "critical", "no complete backup found")
        elif age > limits.backup_age_hours:
            fire("backup_stale", "critical", f"newest backup is {age:.1f} hours old")
        if metrics.get("backup_partial_runs", 0) > 0:
            fire("backup_failed", "warning", "a backup run failed and left a partial")
        if metrics.get("backup_unverified", 0) > 0:
            fire(
                "backup_unverified",
                "critical",
                f"{int(metrics['backup_unverified'])} backup(s) whose signature does "
                "not verify: possible tampering or a wrong key",
            )
    for name, value in metrics.items():
        if name.startswith("disk_used_percent"):
            if value >= limits.disk_critical:
                fire("disk_full", "critical", f"{name} at {value}%")
            elif value >= limits.disk_warning:
                fire("disk_filling", "warning", f"{name} at {value}%")
    if metrics.get("audit_chains_broken", 0) > 0:
        fire("integrity_failure", "critical", "an audit chain does not verify")
    ratio = metrics.get("budget_used_ratio_max", 0)
    if ratio >= 1:
        fire("budget_exhausted", "critical", "an organization's model budget is used")
    elif ratio >= limits.budget_warning:
        fire("budget_high", "warning", f"model budget {ratio:.0%} used")
    if metrics.get("policy_denials_24h", 0) > limits.policy_denials_24h:
        fire("unauthorized_attempts", "warning", "many denied actions in 24 hours")
    if metrics.get("import_failures_24h", 0) > limits.import_failures_24h:
        fire("import_failures", "warning", "many failed imports in 24 hours")
    if metrics.get("engagements_past_retention", 0) > 0:
        fire(
            "retention_due",
            "warning",
            "closed engagements are past their retention period; ask the lead to "
            "request deletion, or record a legal hold",
        )
    if metrics.get("export_conflicts", 0) > 0:
        fire("export_conflicts", "warning", "report exports need reconciliation")
    return alerts


def prometheus(report: Report) -> str:
    lines = []
    for name, value in sorted(report.metrics.items()):
        metric, _, label = name.partition("[")
        labels = f'{{index="{label.rstrip("]")}"}}' if label else ""
        lines.append(f"pn_sentinel_{metric}{labels} {value}")
    for alert in report.alerts:
        lines.append(
            f'pn_sentinel_alert{{name="{alert.name}",severity="{alert.severity}"}} 1'
        )
    return "\n".join(lines) + "\n"


def write_textfile(path: Path, content: str) -> None:
    """Atomic: a collector never reads half a file."""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    os.replace(temporary, path)


def run_check(
    connection: Connection | None,
    paths: Sequence[Path],
    backups: Path | None,
    limits: Thresholds = Thresholds(),
    now: datetime | None = None,
    signer: Path | None = None,
) -> Report:
    report = Report()
    if connection is not None:
        report.metrics.update(database_metrics(connection))
    report.metrics.update(disk_metrics(paths))
    if backups is not None:
        report.metrics.update(backup_metrics(backups, now or datetime.now(UTC), signer))
    report.alerts = evaluate(report.metrics, limits)
    return report


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m packages.observability.monitor")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    check.add_argument("--path", type=Path, action="append", default=[])
    check.add_argument("--backups", type=Path)
    check.add_argument(
        "--signer",
        type=Path,
        help="the backup signing key's public half; verify each backup's signature",
    )
    check.add_argument("--textfile", type=Path)
    check.add_argument("--no-database", action="store_true")
    args = parser.parse_args(argv)
    configure_logging()
    if args.no_database:
        report = run_check(None, args.path, args.backups, signer=args.signer)
    else:
        engine = create_engine(database_url())
        try:
            with engine.connect() as connection:
                report = run_check(
                    connection, args.path, args.backups, signer=args.signer
                )
        finally:
            engine.dispose()
    log.info(
        "monitor.metrics",
        extra={
            name.replace("[", "_").rstrip("]"): value
            for name, value in report.metrics.items()
        },
    )
    for alert in report.alerts:
        log.warning(
            "monitor.alert",
            extra={
                "alert": alert.name,
                "severity": alert.severity,
                "detail": alert.detail,
            },
        )
    if args.textfile:
        write_textfile(args.textfile, prometheus(report))
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
