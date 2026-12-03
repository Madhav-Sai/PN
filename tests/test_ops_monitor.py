import json
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from apps.ops import monitor
from apps.ops.backup import FORMAT, PAYLOADS


@pytest.fixture(autouse=True)
def ample_disk(monkeypatch):
    monkeypatch.setattr(
        monitor.shutil, "disk_usage", lambda path: SimpleNamespace(total=100, used=20)
    )


def published_backup(root, created):
    name = f"{created:%Y%m%dT%H%M%SZ}-12345678"
    directory = root / name
    directory.mkdir()
    files = []
    for payload in PAYLOADS:
        (directory / payload).write_bytes(b"synthetic")
        files.append(
            {
                "file": payload,
                "encrypted_bytes": 9,
                "plaintext_bytes": 18,
                "encrypted_sha256": "1" * 64,
                "plaintext_sha256": "2" * 64,
            }
        )
    (directory / "manifest.json").write_text(
        json.dumps(
            {"format": FORMAT, "id": name, "schema_version": "test", "files": files}
        )
    )
    return directory


def test_stuck_queue_and_expired_lease_raise_local_alerts(
    tmp_path, monkeypatch, capsys
):
    published_backup(tmp_path, datetime.now(UTC))
    metrics = dict.fromkeys(monitor.DATABASE_METRIC_NAMES, 0)
    metrics.update(queued_jobs=2, oldest_queued_seconds=300, expired_leases=1)
    monkeypatch.setattr(monitor, "database_metrics", lambda: metrics)
    assert monitor.main(["--backup-dir", str(tmp_path)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["alerts"] == ["stuck_job_queue", "expired_job_lease"]
    assert report["metrics"]["queued_jobs"] == 2

    metrics.update(oldest_queued_seconds=299, expired_leases=0)
    assert monitor.main(["--backup-dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["alerts"] == []


def test_backup_missing_stale_invalid_and_full_disk(tmp_path, monkeypatch):
    now = datetime(2026, 12, 3, tzinfo=UTC)
    (tmp_path / ".partial-20261203T000000Z-12345678").mkdir()
    assert monitor.backup_metrics(tmp_path, now, 86400)[1] == ["backup_missing"]
    published_backup(tmp_path, now - timedelta(days=1))
    assert monitor.backup_metrics(tmp_path, now, 86400)[1] == ["backup_stale"]
    latest = published_backup(tmp_path, now)
    assert monitor.backup_metrics(tmp_path, now, 86400)[1] == []
    (latest / "database.dump.age").unlink()
    monkeypatch.setattr(
        monitor.shutil, "disk_usage", lambda path: SimpleNamespace(total=100, used=80)
    )
    assert monitor.backup_metrics(tmp_path, now, 86400)[1] == [
        "backup_disk_high",
        "backup_invalid",
    ]


def test_database_metrics_omit_unknown_fields_and_suppress_errors(monkeypatch):
    metrics = dict.fromkeys(monitor.DATABASE_METRIC_NAMES, 0)
    response = subprocess.CompletedProcess(
        [], 0, json.dumps({**metrics, "other": "synthetic private value"}).encode()
    )
    monkeypatch.setattr(monitor.subprocess, "run", lambda *args, **kwargs: response)
    assert monitor.database_metrics() == metrics
    response.stdout = json.dumps({**metrics, "database_bytes": True}).encode()
    assert monitor.database_metrics() is None

    def unavailable(*args, **kwargs):
        raise subprocess.CalledProcessError(
            1, ["fixture"], stderr=b"synthetic private value"
        )

    monkeypatch.setattr(monitor.subprocess, "run", unavailable)
    assert monitor.database_metrics() is None
