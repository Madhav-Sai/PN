"""M7-06: encrypted backups (real age, stand-in sources; no database needed)."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from apps.ops import backup

pytestmark = pytest.mark.skipif(
    shutil.which("age") is None or shutil.which("age-keygen") is None,
    reason="age is not installed",
)
DB = b"PGDMP synthetic dump " * 1000
TAR = b"synthetic evidence store " * 500


def keypair(tmp_path):
    identity = tmp_path / "identity.txt"
    subprocess.run(["age-keygen", "-o", str(identity)], check=True, capture_output=True)
    public = subprocess.run(
        ["age-keygen", "-y", str(identity)], check=True, capture_output=True, text=True
    ).stdout.strip()
    recipients = tmp_path / "recipients.txt"
    recipients.write_text(f"# operator key\n{public}\n")
    return identity, recipients


def emit(data: bytes) -> list[str]:
    return [sys.executable, "-c", f"import sys; sys.stdout.buffer.write({data!r})"]


def commands(db=DB, tar=TAR):
    return {
        "database.dump": emit(db),
        "artifacts.tar": emit(tar),
        "schema_version": emit(b"0059_export_records\n"),
    }


def decrypt(identity, path) -> bytes:
    return subprocess.run(
        ["age", "--decrypt", "-i", str(identity), str(path)],
        check=True,
        capture_output=True,
    ).stdout


def test_a_backup_is_encrypted_complete_and_decryptable_only_with_the_key(tmp_path):
    identity, recipients = keypair(tmp_path)
    keys = backup.read_recipients(recipients)
    path = backup.create(tmp_path / "out", keys, commands())
    manifest = backup.verify(path)
    assert manifest["schema_version"] == "0059_export_records"
    assert sorted(p.name for p in path.iterdir()) == [
        "artifacts.tar.age",
        "database.dump.age",
        "manifest.json",
    ]
    for name, data in (("database.dump", DB), ("artifacts.tar", TAR)):
        encrypted = (path / f"{name}.age").read_bytes()
        assert data[:20] not in encrypted  # No plaintext on disk.
        assert decrypt(identity, path / f"{name}.age") == data
        entry = next(f for f in manifest["files"] if f["file"] == f"{name}.age")
        assert entry["plaintext_sha256"] == hashlib.sha256(data).hexdigest()
        assert entry["plaintext_bytes"] == len(data)
    # The private key is never written next to the backup.
    assert not any(b"AGE-SECRET-KEY" in p.read_bytes() for p in path.iterdir())
    assert (path.stat().st_mode & 0o077) == 0
    (tmp_path / "other").mkdir()
    other, _ = keypair(tmp_path / "other")
    with pytest.raises(subprocess.CalledProcessError):
        decrypt(other, path / "database.dump.age")


def test_tampering_is_detected_without_the_key(tmp_path):
    _, recipients = keypair(tmp_path)
    path = backup.create(
        tmp_path / "out", backup.read_recipients(recipients), commands()
    )
    target = path / "database.dump.age"
    data = bytearray(target.read_bytes())
    data[-1] ^= 1
    target.write_bytes(bytes(data))
    with pytest.raises(backup.BackupError, match="hash does not match"):
        backup.verify(path)
    (path / "artifacts.tar.age").unlink()
    with pytest.raises(backup.BackupError, match="missing|does not match"):
        backup.verify(path)


def test_verify_requires_both_payloads_and_valid_metadata(tmp_path):
    _, recipients = keypair(tmp_path)
    path = backup.create(
        tmp_path / "out", backup.read_recipients(recipients), commands()
    )
    manifest_path = path / "manifest.json"
    manifest = backup.verify(path)
    db, artifacts = manifest["files"]
    for files in (
        [],
        [db],
        [db, db],
        [{**db, "file": "unexpected.age"}, artifacts],
        [{**db, "encrypted_sha256": "not-a-digest"}, artifacts],
        [{**db, "plaintext_sha256": None}, artifacts],
        [{**db, "plaintext_bytes": True}, artifacts],
        ["database.dump.age", artifacts],
    ):
        manifest_path.write_text(json.dumps({**manifest, "files": files}))
        with pytest.raises(backup.BackupError, match="manifest|metadata"):
            backup.verify(path)

    manifest_path.write_text(json.dumps(manifest))
    evidence = path / "artifacts.tar.age"
    external = tmp_path / "external.age"
    evidence.rename(external)
    evidence.symlink_to(external)
    with pytest.raises(backup.BackupError, match="not a regular file"):
        backup.verify(path)


def test_create_syncs_payloads_and_publication_before_pruning(tmp_path, monkeypatch):
    _, recipients = keypair(tmp_path)
    destination = tmp_path / "nested" / "backups"
    events = []
    fsync = os.fsync
    rename = Path.rename

    def record_sync(descriptor):
        fsync(descriptor)
        events.append(os.fstat(descriptor).st_ino)

    def record_rename(path, target):
        result = rename(path, target)
        events.append("rename")
        return result

    def record_prune(*args):
        events.append("prune")
        return []

    monkeypatch.setattr(backup.os, "fsync", record_sync)
    monkeypatch.setattr(Path, "rename", record_rename)
    monkeypatch.setattr(backup, "sources", commands)
    monkeypatch.setattr(backup, "prune", record_prune)
    assert (
        backup.main(
            ["create", "--to", str(destination), "--recipients", str(recipients)]
        )
        == 0
    )
    (published,) = destination.iterdir()
    assert events == [
        tmp_path.stat().st_ino,
        destination.parent.stat().st_ino,
        (published / "database.dump.age").stat().st_ino,
        (published / "artifacts.tar.age").stat().st_ino,
        (published / "manifest.json").stat().st_ino,
        published.stat().st_ino,
        "rename",
        destination.stat().st_ino,
        "prune",
    ]


def test_publication_sync_failure_prevents_pruning(tmp_path, monkeypatch, capsys):
    _, recipients = keypair(tmp_path)
    destination = tmp_path / "backups"
    previous = backup.create(
        destination, backup.read_recipients(recipients), commands()
    )
    sync_directory = backup._sync_directory

    def fail_destination_sync(path):
        if path == destination:
            raise OSError("simulated publication sync failure")
        sync_directory(path)

    def unexpected_prune(*args):
        pytest.fail("prune ran after the backup could not be synchronized")

    monkeypatch.setattr(backup, "sources", commands)
    monkeypatch.setattr(backup, "_sync_directory", fail_destination_sync)
    monkeypatch.setattr(backup, "prune", unexpected_prune)
    assert (
        backup.main(
            ["create", "--to", str(destination), "--recipients", str(recipients)]
        )
        == 1
    )
    assert "could not be written or synchronized" in capsys.readouterr().err
    backup.verify(previous)


@pytest.mark.parametrize(
    "bad",
    [
        {"database.dump": [sys.executable, "-c", "import sys; sys.exit(3)"]},
        {"artifacts.tar": emit(b"")},
    ],
)
def test_a_failed_source_leaves_no_backup_behind(tmp_path, bad):
    _, recipients = keypair(tmp_path)
    out = tmp_path / "out"
    with pytest.raises(backup.BackupError):
        backup.create(out, backup.read_recipients(recipients), {**commands(), **bad})
    assert list(out.iterdir()) == []


@pytest.mark.parametrize(
    "content, error",
    [
        ("", "lists no keys"),
        ("AGE-SECRET-KEY-1QQQQ", "holds a private key"),
        ("ssh-ed25519 AAAA", "age public keys"),
    ],
)
def test_recipients_must_be_public_age_keys(tmp_path, content, error):
    path = tmp_path / "recipients.txt"
    path.write_text(content)
    with pytest.raises(backup.BackupError, match=error):
        backup.read_recipients(path)


def test_retention_keeps_the_newest_and_only_touches_its_own_backups(tmp_path):
    now = datetime(2026, 12, 3, tzinfo=UTC)
    names = []
    for days in range(0, 50, 5):
        moment = now - timedelta(days=days)
        name = f"{moment:%Y%m%dT%H%M%SZ}-0000000{days % 10}"
        (tmp_path / name).mkdir()
        names.append(name)
    (tmp_path / "operator-notes").mkdir()
    stale = tmp_path / f".partial-{(now - timedelta(days=2)):%Y%m%dT%H%M%SZ}-aaaaaaaa"
    fresh = tmp_path / f".partial-{now:%Y%m%dT%H%M%SZ}-bbbbbbbb"
    stale.mkdir()
    fresh.mkdir()
    removed = backup.prune(tmp_path, keep_days=30, keep_min=3, now=now)
    left = sorted(p.name for p in tmp_path.iterdir())
    # 0..30 days kept (7 backups), 35..45 removed, unrelated and fresh partial kept.
    assert len([n for n in left if n[0].isdigit()]) == 7
    assert "operator-notes" in left and fresh.name in left and stale.name not in left
    assert len(removed) == 4
    # keep_min wins over age.
    removed = backup.prune(tmp_path, keep_days=0, keep_min=2, now=now)
    assert len([p for p in tmp_path.iterdir() if p.name[0].isdigit()]) == 2
    with pytest.raises(backup.BackupError):
        backup.prune(tmp_path, keep_days=0, keep_min=0, now=now)


def test_the_command_line_writes_and_verifies(tmp_path, monkeypatch, capsys):
    _, recipients = keypair(tmp_path)
    monkeypatch.setattr(backup, "sources", commands)
    assert (
        backup.main(
            ["create", "--to", str(tmp_path / "out"), "--recipients", str(recipients)]
        )
        == 0
    )
    written = capsys.readouterr().out
    assert "backup written and verified" in written
    (path,) = (tmp_path / "out").iterdir()
    assert backup.main(["verify", "--backup", str(path)]) == 0
    manifest = json.loads((path / "manifest.json").read_text())
    assert manifest["format"] == "pn-sentinel-backup/1"
