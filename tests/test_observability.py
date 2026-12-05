"""M7-08: structured logs without secrets, request logs, metrics and alert rules."""

import io
import json
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.correlation import CorrelationMiddleware
from apps.api.request_log import RequestLogMiddleware
from packages.observability import monitor
from packages.observability.logs import JsonFormatter, configure_logging

# Built at runtime so no scanner sees a literal credential in the repository.
AWS_KEY = "AKIA" + "Q" * 4 + "7" * 12
PASSWORD = "hunter" + "2-" + "x" * 12


@pytest.fixture
def captured():
    stream = io.StringIO()
    configure_logging("DEBUG", stream)
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if h.get_name() != "pn-json"]


def test_log_lines_are_json_and_never_carry_secret_fields(captured):
    log = logging.getLogger("pn.test")
    log.info(
        "user signed in",
        extra={
            "password": PASSWORD,
            "client_secret": "abc",
            "Authorization": "Bearer abc",
            "session_id": "s",
            "api_key": 1234,
            "count": 3,
            "note": f"aws key {AWS_KEY} in a field",
            "nested": {"password": PASSWORD},
        },
    )
    (line,) = captured()
    assert line["event"] == "user signed in" and line["level"] == "info"
    for name in ("password", "client_secret", "Authorization", "session_id", "api_key"):
        assert line[name] == "[redacted]", name
    assert line["count"] == 3
    raw = json.dumps(line)
    assert PASSWORD not in raw and AWS_KEY not in raw


def test_a_secret_in_the_message_itself_is_masked(captured):
    logging.getLogger("pn.test").warning("failed with key %s", AWS_KEY)
    (line,) = captured()
    assert AWS_KEY not in line["event"]


def test_exceptions_log_their_type_not_their_message(captured):
    try:
        raise ValueError(f"connection to db with password {PASSWORD}")
    except ValueError:
        logging.getLogger("pn.test").exception("query failed")
    (line,) = captured()
    assert line["exception"] == "ValueError"
    assert PASSWORD not in json.dumps(line)


def test_long_and_unreadable_values_are_bounded(captured):
    logging.getLogger("pn.test").info(
        "x", extra={"blob": "a b " * 1000, "nul": "a\x00b"}
    )
    (line,) = captured()
    assert len(line["blob"]) <= 500
    assert line["nul"] == "[withheld]"


def test_every_request_logs_its_route_template_and_correlation_id(captured):
    app = FastAPI()

    @app.get("/v1/things/{thing_id}")
    def thing(thing_id: str) -> dict[str, str]:
        return {"id": thing_id}

    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(CorrelationMiddleware)
    client = TestClient(app)
    response = client.get("/v1/things/client-name-secret?token=QZX-not-hex")
    assert response.status_code == 200
    client.get("/nowhere")
    lines = [line for line in captured() if line["event"] == "http.request"]
    first, missing = lines
    assert first["route"] == "/v1/things/{thing_id}"
    assert first["status"] == 200 and first["method"] == "GET"
    assert first["correlation_id"] == response.headers["x-correlation-id"]
    UUID(first["correlation_id"])
    logged = json.dumps(lines)
    # Neither the raw path nor the query string is ever logged. (A distinctive
    # value: a short one like "abc" can occur inside a random correlation ID.)
    assert "client-name-secret" not in logged and "QZX-not-hex" not in logged
    assert missing["route"] == "unmatched" and missing["status"] == 404


def test_formatter_works_without_a_correlation_id():
    record = logging.makeLogRecord({"msg": "hi", "levelname": "INFO", "name": "x"})
    assert "correlation_id" not in json.loads(JsonFormatter().format(record))


# Alert rules ----------------------------------------------------------------


def names(alerts):
    return {(a.name, a.severity) for a in alerts}


def test_a_stuck_job_raises_a_critical_alert():
    alerts = monitor.evaluate({"leases_expired_unreleased": 2}, monitor.Thresholds())
    assert names(alerts) == {("stuck_jobs", "critical")}
    assert (
        monitor.evaluate({"leases_expired_unreleased": 0}, monitor.Thresholds()) == []
    )


def test_queue_and_dispatch_stalls_warn():
    alerts = monitor.evaluate(
        {"task_queue_oldest_seconds": 901, "outbox_undispatched_oldest_seconds": 301},
        monitor.Thresholds(),
    )
    assert names(alerts) == {
        ("queue_stalled", "warning"),
        ("dispatch_stalled", "warning"),
    }


def backups_dir(tmp_path, *ages_hours, partial=False, now):
    for age in ages_hours:
        moment = now - timedelta(hours=age)
        path = tmp_path / f"{moment:%Y%m%dT%H%M%SZ}-0000abcd"
        path.mkdir()
        (path / "manifest.json").write_text("{}")
        (path / "manifest.sig").write_bytes(b"sig")
    if partial:
        (tmp_path / f".partial-{now:%Y%m%dT%H%M%SZ}-0000ffff").mkdir()
    return tmp_path


NOW = datetime(2026, 12, 4, 6, tzinfo=UTC)


@pytest.mark.parametrize(
    ("ages", "partial", "expected"),
    [
        ((2, 26.5), False, set()),
        ((30, 54), False, {("backup_stale", "critical")}),
        ((), False, {("backup_missing", "critical")}),
        ((3,), True, {("backup_failed", "warning")}),
    ],
)
def test_backup_freshness_alerts(tmp_path, ages, partial, expected):
    directory = backups_dir(tmp_path, *ages, partial=partial, now=NOW)
    (tmp_path / "unrelated").mkdir()
    metrics = monitor.backup_metrics(directory, NOW)
    assert names(monitor.evaluate(metrics, monitor.Thresholds())) == expected


def test_a_directory_without_a_signed_manifest_is_not_a_backup(tmp_path):
    unsigned = tmp_path / f"{NOW:%Y%m%dT%H%M%SZ}-0000abcd"
    unsigned.mkdir()
    assert monitor.backup_metrics(tmp_path, NOW)["backup_newest_age_hours"] == -1
    (unsigned / "manifest.json").write_text("{}")
    assert monitor.backup_metrics(tmp_path, NOW)["backup_newest_age_hours"] == -1


@pytest.mark.parametrize(
    ("used", "expected"),
    [
        (79.9, set()),
        (80, {("disk_filling", "warning")}),
        (95, {("disk_full", "critical")}),
    ],
)
def test_disk_thresholds(used, expected):
    metrics = {"disk_used_percent[0]": used}
    assert names(monitor.evaluate(metrics, monitor.Thresholds())) == expected


def test_integrity_budget_and_abuse_alerts():
    alerts = monitor.evaluate(
        {
            "audit_chains_broken": 1,
            "budget_used_ratio_max": 0.85,
            "policy_denials_24h": 21,
            "import_failures_24h": 11,
            "export_conflicts": 1,
            "engagements_past_retention": 2,
        },
        monitor.Thresholds(),
    )
    assert names(alerts) == {
        ("integrity_failure", "critical"),
        ("budget_high", "warning"),
        ("unauthorized_attempts", "warning"),
        ("import_failures", "warning"),
        ("export_conflicts", "warning"),
        ("retention_due", "warning"),
    }
    exhausted = monitor.evaluate({"budget_used_ratio_max": 1.0}, monitor.Thresholds())
    assert names(exhausted) == {("budget_exhausted", "critical")}


def test_exit_codes_and_prometheus_output(tmp_path):
    report = monitor.Report({"tasks_queued": 3, "disk_used_percent[0]": 50.0})
    assert report.exit_code == 0
    report.alerts = [monitor.Alert("backup_failed", "warning", "x")]
    assert report.exit_code == 1
    report.alerts.append(monitor.Alert("stuck_jobs", "critical", "x"))
    assert report.exit_code == 2
    text = monitor.prometheus(report)
    assert "pn_sentinel_tasks_queued 3" in text
    assert 'pn_sentinel_disk_used_percent{index="0"} 50.0' in text
    assert 'pn_sentinel_alert{name="stuck_jobs",severity="critical"} 1' in text
    target = tmp_path / "pn.prom"
    monitor.write_textfile(target, text)
    assert target.read_text() == text and not list(tmp_path.glob(".*.tmp"))


def test_the_command_runs_without_a_database_and_reports_by_exit_code(tmp_path, capsys):
    code = monitor.main(
        [
            "check",
            "--no-database",
            "--path",
            str(tmp_path),
            "--backups",
            str(tmp_path / "none"),
            "--textfile",
            str(tmp_path / "out.prom"),
        ]
    )
    assert code == 2  # No backup at all is critical.
    assert "backup_missing" in (tmp_path / "out.prom").read_text()
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if h.get_name() != "pn-json"]
    del capsys


@pytest.mark.parametrize(
    "extra, message",
    [
        ({"detail": "SNMP community string: Zx9-pq81-Lm"}, "ok"),
        ({}, "login with kennwort %s" % "hunter2-abc"),
        ({"items": ["kennwort hunter2-abc"]}, "ok"),
        ({"authcode": "Zx9-pq81-Lm"}, "ok"),
        ({"code": "Zx9-pq81-Lm"}, "ok"),
        ({"database_dsn": "postgresql://u:Zx9-pq81-Lm@db/x"}, "ok"),
    ],
)
def test_flagged_values_and_more_secret_names_are_withheld(captured, extra, message):
    """Review M7-08: values the redactor flags but cannot mask were logged in full."""
    logging.getLogger("pn.test").info(message, extra=extra)
    (line,) = captured()
    raw = json.dumps(line)
    assert "Zx9-pq81-Lm" not in raw and "hunter2-abc" not in raw


def test_route_templates_and_ids_are_still_logged(captured):
    logging.getLogger("pn.test").info(
        "http.request",
        extra={
            "route": "/v1/things/{thing_id}",
            "object": "3f2b9c1e-1111-4222-8333-944455556666",
        },
    )
    (line,) = captured()
    assert line["route"] == "/v1/things/{thing_id}"
    assert line["object"].startswith("3f2b9c1e")


def test_s13_with_a_signer_only_verified_backups_count(tmp_path):
    """S-13 and its review: only a backup whose signature verifies, whose signed
    manifest names its own folder, with no symbolic links and every listed file at
    its signed size, counts as fresh."""
    import json
    import subprocess

    from apps.ops.backup import sign

    key, public = tmp_path / "sign.pem", tmp_path / "sign.pub"
    subprocess.run(
        ["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(key)], check=True
    )
    subprocess.run(
        ["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(public)],
        check=True,
    )
    store = tmp_path / "backups"
    store.mkdir()

    def make(name, data=b"encrypted"):
        folder = store / name
        folder.mkdir()
        (folder / "database.dump.age").write_bytes(data)
        manifest = {
            "id": name,
            "files": [{"file": "database.dump.age", "encrypted_bytes": len(data)}],
        }
        (folder / "manifest.json").write_text(json.dumps(manifest))
        sign(folder / "manifest.json", key)
        return folder

    old = make(f"{NOW - timedelta(days=30):%Y%m%dT%H%M%SZ}-0000aaaa")
    metrics = monitor.backup_metrics(store, NOW, public)
    assert metrics["backup_newest_age_hours"] == 720
    assert metrics["backup_unverified"] == 0

    # Replay: the old signed manifest copied into a newly named folder.
    replay = store / f"{NOW:%Y%m%dT%H%M%SZ}-0000bbbb"
    replay.mkdir()
    for name in ("manifest.json", "manifest.sig", "database.dump.age"):
        (replay / name).write_bytes((old / name).read_bytes())
    # The same, by symbolic links.
    linked = store / f"{NOW:%Y%m%dT%H%M%SZ}-0000cccc"
    linked.mkdir()
    for name in ("manifest.json", "manifest.sig", "database.dump.age"):
        (linked / name).symlink_to(old / name)
    # Signed, but the data file is missing; and a forged signature.
    gutted = make(f"{NOW:%Y%m%dT%H%M%SZ}-0000dddd")
    (gutted / "database.dump.age").unlink()
    forged = store / f"{NOW:%Y%m%dT%H%M%SZ}-0000eeee"
    forged.mkdir()
    (forged / "manifest.json").write_text("{}")
    (forged / "manifest.sig").write_bytes(b"\0" * 64)

    metrics = monitor.backup_metrics(store, NOW, public)
    assert metrics["backup_newest_age_hours"] == 720  # Still only the old one.
    assert metrics["backup_unverified"] == 4
    found = names(monitor.evaluate(metrics, monitor.Thresholds()))
    assert ("backup_unverified", "critical") in found
    assert ("backup_stale", "critical") in found

    # A genuine new backup counts.
    make(f"{NOW:%Y%m%dT%H%M%SZ}-0000ffff")
    assert monitor.backup_metrics(store, NOW, public)["backup_newest_age_hours"] == 0
