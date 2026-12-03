"""Encrypted backup of the database and evidence store (M7-06). Standard library only.

    python3 -m apps.ops.backup create --to DIR --recipients FILE [--keep-days 30 --keep-min 7]
    python3 -m apps.ops.backup prune  --to DIR [--keep-days 30 --keep-min 7]
    python3 -m apps.ops.backup verify --backup DIR/<id>

`create` streams a custom-format `pg_dump` from the running database container and
a tar of the API's evidence store, encrypting each with `age` to the recipients'
public keys as it is read. Plaintext never touches the disk. The host holds only
public keys, so a stolen host or backup disk cannot decrypt a backup: the private
identity is kept offline by the operator (see docs/operations/backup-restore.md).

Each backup is a directory `<UTC time>-<random>` holding `database.dump.age`,
`artifacts.tar.age` and `manifest.json` (sizes and SHA-256 of the encrypted and
plaintext streams, schema version, git commit). It is written under a temporary
name. The files and directory are synchronized before publication, and the
destination is synchronized before the backup can trigger retention pruning.
Secrets (database passwords, OIDC client secret) are not backed up: they are
re-issued on restore, keeping keys apart from backups.

PN_COMPOSE overrides the Compose arguments, for example
`-p pn-sentinel-staging -f compose.yaml -f infra/staging-local/compose.yaml`.
"""

import argparse
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any

FORMAT = "pn-sentinel-backup/1"
NAME = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")
CHUNK = 1 << 20
DEFAULT_COMPOSE = "-f compose.yaml"
AGE_RECIPIENT = re.compile(r"age1[0-9a-z]{58}")
STREAMS = ("database.dump", "artifacts.tar")
PAYLOADS = frozenset(f"{stream}.age" for stream in STREAMS)
SHA256 = re.compile(r"[0-9a-f]{64}")


class BackupError(Exception):
    pass


def compose_command() -> list[str]:
    return [
        "docker",
        "compose",
        *shlex.split(os.environ.get("PN_COMPOSE", DEFAULT_COMPOSE)),
    ]


def sources() -> dict[str, list[str]]:
    """Each source is a command that writes one plaintext stream to stdout."""
    compose = compose_command()
    return {
        "database.dump": [
            *compose,
            "exec",
            "-T",
            "db",
            "pg_dump",
            "--format=custom",
            "--username=pn_dev",
            "--dbname=pn_sentinel",
        ],
        "artifacts.tar": [
            *compose,
            "exec",
            "-T",
            "api",
            "sh",
            "-c",
            'tar -C "${ARTIFACT_ROOT:?}" -cf - .',
        ],
        "schema_version": [
            *compose,
            "exec",
            "-T",
            "db",
            "psql",
            "--username=pn_dev",
            "--dbname=pn_sentinel",
            "--tuples-only",
            "--no-align",
            "--command=SELECT version_num FROM public.alembic_version",
        ],
    }


def read_recipients(path: Path) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise BackupError("recipients file cannot be read") from None
    keys = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    if not keys:
        raise BackupError("recipients file lists no keys")
    for key in keys:
        if key.startswith("AGE-SECRET-KEY-"):
            raise BackupError(
                "recipients file holds a private key; keep it offline and list only "
                "public keys (age1...)"
            )
        if not AGE_RECIPIENT.fullmatch(key):
            raise BackupError("recipients file must list age public keys (age1...)")
    return keys


def _pump(source: IO[bytes], sink: IO[bytes], digest: Any, counter: list[int]) -> None:
    while chunk := source.read(CHUNK):
        digest.update(chunk)
        counter[0] += len(chunk)
        sink.write(chunk)
    sink.close()


def encrypt_stream(
    command: Sequence[str], recipients: list[str], target: Path
) -> dict[str, Any]:
    """Run command | age -r ... > target, hashing the plaintext in between."""
    age = ["age", "--encrypt", *[arg for key in recipients for arg in ("-r", key)]]
    with target.open("xb") as out:
        # Child errors go to the operator's terminal; nothing here echoes data.
        producer = subprocess.Popen(command, stdout=subprocess.PIPE)
        encryptor = subprocess.Popen(age, stdin=subprocess.PIPE, stdout=out)
        assert producer.stdout is not None and encryptor.stdin is not None
        plain = hashlib.sha256()
        size = [0]
        try:
            _pump(producer.stdout, encryptor.stdin, plain, size)
        except BrokenPipeError:
            pass  # age exited early; its return code says why.
        finally:
            producer.stdout.close()
        produced = producer.wait()
        encrypted = encryptor.wait()
        if produced != 0:
            raise BackupError(f"{target.name}: source command failed ({produced})")
        if encrypted != 0:
            raise BackupError(f"{target.name}: encryption failed ({encrypted})")
        if size[0] == 0:
            raise BackupError(f"{target.name}: source produced no data")
        os.fsync(out.fileno())
    return {
        "file": target.name,
        "plaintext_sha256": plain.hexdigest(),
        "plaintext_bytes": size[0],
        "encrypted_sha256": file_sha256(target),
        "encrypted_bytes": target.stat().st_size,
    }


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _output(command: Sequence[str]) -> str:
    try:
        result = subprocess.run(command, capture_output=True, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    value = result.stdout.decode("utf-8", "replace").strip()
    return value if re.fullmatch(r"[0-9A-Za-z_.-]{1,64}", value) else "unknown"


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _create_destination(path: Path) -> None:
    parents = []
    directory = path
    while not directory.exists():
        directory = directory.parent
        parents.append(directory)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    for parent in reversed(parents):
        _sync_directory(parent)


def create(
    destination: Path,
    recipients: list[str],
    commands: dict[str, list[str]] | None = None,
    now: datetime | None = None,
) -> Path:
    if shutil.which("age") is None:
        raise BackupError("age is not installed")
    commands = commands or sources()
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    name = f"{moment:%Y%m%dT%H%M%SZ}-{secrets.token_hex(4)}"
    partial = destination / f".partial-{name}"
    try:
        _create_destination(destination)
        partial.mkdir(mode=0o700)
    except OSError as error:
        raise BackupError(
            "backup directory could not be created or synchronized"
        ) from error
    try:
        files = [
            encrypt_stream(commands[stream], recipients, partial / f"{stream}.age")
            for stream in STREAMS
        ]
        manifest = {
            "format": FORMAT,
            "id": name,
            "created_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "schema_version": _output(commands["schema_version"]),
            "git_commit": _output(["git", "rev-parse", "--short=12", "HEAD"]),
            "encryption": "age (X25519 recipients)",
            "recipients": recipients,
            "files": files,
            # The database is dumped before the evidence store, so every artifact the
            # dump references was already stored; objects added in between are extra.
            "order": list(STREAMS),
        }
        with (partial / "manifest.json").open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        _sync_directory(partial)
        final = destination / name
        partial.rename(final)
        _sync_directory(destination)
    except OSError as error:
        shutil.rmtree(partial, ignore_errors=True)
        raise BackupError("backup could not be written or synchronized") from error
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return final


def inspect_backup(backup: Path) -> dict[str, Any]:
    """Validate the manifest and encrypted file sizes without reading payloads."""
    try:
        path = backup / "manifest.json"
        if path.is_symlink() or not path.is_file():
            raise BackupError("manifest missing or unreadable")
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        raise BackupError("manifest missing or unreadable") from None
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BackupError("not a PN Sentinel backup")
    backup_id = manifest.get("id")
    if not isinstance(backup_id, str) or not NAME.fullmatch(backup_id):
        raise BackupError("manifest has an invalid backup ID")
    schema_version = manifest.get("schema_version")
    if not isinstance(schema_version, str) or not schema_version:
        raise BackupError("manifest has no schema version")
    files = manifest.get("files")
    if not isinstance(files, list) or len(files) != len(PAYLOADS):
        raise BackupError("manifest must list both backup payloads exactly once")
    seen: set[str] = set()
    for entry in files:
        name = entry.get("file") if isinstance(entry, dict) else None
        if not isinstance(name, str) or name not in PAYLOADS or name in seen:
            raise BackupError("manifest must list both backup payloads exactly once")
        seen.add(name)
        for prefix in ("encrypted", "plaintext"):
            size = entry.get(f"{prefix}_bytes")
            digest = entry.get(f"{prefix}_sha256")
            if (
                type(size) is not int
                or size <= 0
                or not isinstance(digest, str)
                or not SHA256.fullmatch(digest)
            ):
                raise BackupError(f"{name}: invalid {prefix} metadata")
        path = backup / name
        if path.is_symlink() or not path.is_file():
            raise BackupError(f"{name}: missing or not a regular file")
        try:
            if path.stat().st_size != entry["encrypted_bytes"]:
                raise BackupError(f"{name}: size does not match the manifest")
        except OSError as error:
            raise BackupError(f"{name}: unreadable") from error
    return manifest


def verify(backup: Path) -> dict[str, Any]:
    """Check both encrypted SHA-256 values against the manifest. Needs no key."""
    manifest = inspect_backup(backup)
    for entry in manifest["files"]:
        name = entry["file"]
        try:
            digest = file_sha256(backup / name)
        except OSError as error:
            raise BackupError(f"{name}: unreadable") from error
        if digest != entry["encrypted_sha256"]:
            raise BackupError(f"{name}: hash does not match the manifest")
    return manifest


def prune(
    destination: Path, keep_days: int, keep_min: int, now: datetime | None = None
) -> list[str]:
    """Delete complete backups older than keep_days, always keeping the newest
    keep_min. Only names this tool writes are touched; failed partial runs older
    than a day are removed too."""
    if keep_min < 1:
        raise BackupError("keep at least one backup")
    moment = now or datetime.now(UTC)
    cutoff = moment - timedelta(days=keep_days)
    backups = sorted(
        (p for p in destination.iterdir() if p.is_dir() and NAME.fullmatch(p.name)),
        key=lambda p: p.name,
        reverse=True,
    )
    removed = []
    for path in backups[keep_min:]:
        created = datetime.strptime(path.name[:16], "%Y%m%dT%H%M%SZ").replace(
            tzinfo=UTC
        )
        if created < cutoff:
            shutil.rmtree(path)
            removed.append(path.name)
    for path in destination.glob(".partial-*"):
        stamp = path.name.removeprefix(".partial-")
        if NAME.fullmatch(stamp):
            created = datetime.strptime(stamp[:16], "%Y%m%dT%H%M%SZ").replace(
                tzinfo=UTC
            )
            if created < moment - timedelta(days=1):
                shutil.rmtree(path)
                removed.append(path.name)
    return removed


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m apps.ops.backup")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("create")
    make.add_argument("--to", type=Path, required=True)
    make.add_argument("--recipients", type=Path, required=True)
    trim = commands.add_parser("prune")
    trim.add_argument("--to", type=Path, required=True)
    for sub in (make, trim):
        sub.add_argument("--keep-days", type=int, default=30)
        sub.add_argument("--keep-min", type=int, default=7)
    check = commands.add_parser("verify")
    check.add_argument("--backup", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            path = create(args.to, read_recipients(args.recipients))
            verify(path)
            print(f"backup written and verified: {path}")
            removed = prune(args.to, args.keep_days, args.keep_min)
        elif args.command == "prune":
            removed = prune(args.to, args.keep_days, args.keep_min)
        else:
            manifest = verify(args.backup)
            print(f"backup {manifest['id']} matches its manifest")
            return 0
    except BackupError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    for name in removed:
        print(f"removed expired backup: {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
