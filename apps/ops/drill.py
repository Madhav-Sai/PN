"""Restore drill and crash simulation (M7-07). Standard library only.

    python3 -m apps.ops.drill fingerprint                      > before.json
    python3 -m apps.ops.drill restore --backup B --identity KEY --before before.json
    python3 -m apps.ops.drill crash

`fingerprint` reads the live database selected by PN_COMPOSE. It records table
digests in `sentinel` and `sentinel_graph`, the Alembic revision, the stop flags
and a recomputation of every organization's audit chain.

`restore` builds a throwaway stack under its own Compose project (`pn-sentinel-drill`),
recreates the roles, restores the dump, extracts the evidence store into a private
temporary directory, then checks:
  * the decrypted streams match the manifest's plaintext SHA-256,
  * every artifact row's object exists with the recorded size and SHA-256,
  * the restored fingerprint equals `--before` (tables, stop flags, audit chains),
and prints the elapsed time against the 4-hour RTO target. The temporary plaintext
and the drill stack are removed afterwards (`--keep` leaves the stack up).

`crash` (on the drill stack) commits numbered writes while the database container is
killed with SIGKILL, restarts it, and checks that every acknowledged commit survived,
the stop flags held, and every audit chain is intact. SIGKILL of the container is not
a power cut (the host page cache survives); a real power-off test needs the target
hardware (M7-04).
"""

import argparse
import hashlib
import json
import os
import selectors
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

DRILL_PROJECT = "pn-sentinel-drill"
ROOT = Path(__file__).resolve().parents[2]
RTO_SECONDS = 4 * 3600
FINGERPRINT_VERSION = 2
CRASH_ACK_TIMEOUT = 30

FINGERPRINT_SQL = r"""
SELECT json_build_object(
  'version', %(version)s,
  'schema_version', (SELECT json_agg(version_num ORDER BY version_num)
                     FROM public.alembic_version),
  'tables', (
    SELECT json_object_agg(name, value ORDER BY name) FROM (
      SELECT n.nspname || '.' || c.relname AS name,
             (xpath('/row/v/text()', query_to_xml(format(
                'SELECT count(*) || '':'' || coalesce(md5(string_agg(md5(t::text), '''' '
                'ORDER BY md5(t::text))), '''') AS v FROM %I.%I t', n.nspname, c.relname),
                false, true, '')))[1]::text AS value
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
      WHERE n.nspname IN ('sentinel', 'sentinel_graph') AND c.relkind IN ('r', 'p')
    ) tables),
  'global_stop', (SELECT json_agg(stopped) FROM sentinel.global_controls),
  'engagement_stops', (
    SELECT coalesce(json_object_agg(id, stop_flag ORDER BY id), '{}')
    FROM sentinel.engagements),
  'audit', (
    SELECT coalesce(json_object_agg(org_id, broken ORDER BY org_id), '{}') FROM (
      SELECT org_id, count(*) FILTER (WHERE NOT valid) AS broken FROM (
        SELECT org_id,
               sequence = row_number() OVER w
               AND previous_hash = coalesce(lag(event_hash) OVER w, %(genesis)s)
               AND event_hash = sentinel.audit_event_hash(
                   previous_hash, org_id, sequence, id, actor_id, action, object_type,
                   object_id, object_revision, outcome, reason, correlation_id,
                   event_time) AS valid
        FROM sentinel.audit_events
        WINDOW w AS (PARTITION BY org_id ORDER BY sequence)) checked
      GROUP BY org_id) chains),
  'artifacts', (
    SELECT coalesce(json_agg(json_build_array(object_key, sha256, size_bytes)
                    ORDER BY object_key), '[]')
    FROM sentinel.artifacts)
)
"""


class DrillError(Exception):
    pass


def compose(project_args: str | None = None) -> list[str]:
    args = project_args or os.environ.get("PN_COMPOSE", "-f compose.yaml")
    return ["docker", "compose", *shlex.split(args)]


def drill_compose() -> list[str]:
    if os.environ.get("PN_COMPOSE_FILES", "-f compose.yaml") != "-f compose.yaml":
        raise DrillError("restore and crash use the repository compose.yaml only")
    return ["docker", "compose", "-p", DRILL_PROJECT, "-f", str(ROOT / "compose.yaml")]


def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(command, cwd=ROOT, **kwargs)
    if result.returncode != 0:
        raise DrillError(
            f"step failed ({result.returncode}): {' '.join(command[:6])} ..."
        )
    return result


# Must equal packages.database.audit.GENESIS (pinned by tests/test_drill.py); not
# imported, so the drill runs on a host without the project's dependencies.
GENESIS = "0" * 64


def psql(base: list[str], sql: str) -> str:
    result = run(
        [
            *base,
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            "pn_dev",
            "-d",
            "pn_sentinel",
            "-v",
            "ON_ERROR_STOP=1",
            "-At",
            "-c",
            sql,
        ],
        capture_output=True,
    )
    return result.stdout.decode("utf-8").strip()


def fingerprint(base: list[str]) -> dict[str, Any]:
    sql = FINGERPRINT_SQL.replace("%(genesis)s", f"'{GENESIS}'").replace(
        "%(version)s", str(FINGERPRINT_VERSION)
    )
    value: dict[str, Any] = json.loads(psql(base, sql))
    return value


def compare(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    problems = []
    for name in sorted(set(before["tables"]) | set(after["tables"])):
        if before["tables"].get(name) != after["tables"].get(name):
            problems.append(f"table {name} differs")
    for key in ("schema_version", "global_stop", "engagement_stops", "artifacts"):
        if before[key] != after[key]:
            problems.append(f"{key} differs")
    broken = {org: n for org, n in after["audit"].items() if n}
    if broken:
        problems.append(f"audit chain broken for {len(broken)} organization(s)")
    if before["audit"].keys() != after["audit"].keys():
        problems.append("audit chains missing or added")
    return problems


def _sha256(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def check_objects(store: Path, artifacts: list[list[Any]]) -> list[str]:
    problems = []
    for key, sha256, size in artifacts:
        path = store / key
        if not path.is_file():
            problems.append(f"object missing for an artifact ({sha256[:12]})")
            continue
        if _sha256(path) != (sha256, size):
            problems.append(f"object does not match its record ({sha256[:12]})")
    return problems


def decrypt(identity: Path, source: Path, target: Path, expected: str) -> None:
    with target.open("xb") as out:
        run(["age", "--decrypt", "-i", str(identity), str(source)], stdout=out)
    if _sha256(target)[0] != expected:
        raise DrillError(f"{source.name}: plaintext does not match the manifest")


def restore(
    backup: Path, identity: Path, before: dict[str, Any], keep: bool
) -> dict[str, Any]:
    from apps.ops.backup import BackupError, verify

    started = time.monotonic()
    if before.get("version") != FINGERPRINT_VERSION:
        raise DrillError("fingerprint format changed; take a new source fingerprint")
    try:
        manifest = verify(backup)
    except BackupError as error:
        raise DrillError(str(error)) from error
    plain = {f["file"]: f["plaintext_sha256"] for f in manifest["files"]}
    base = drill_compose()
    work = Path(tempfile.mkdtemp(prefix="pn-drill-"))
    os.chmod(work, 0o700)
    try:
        run([*base, "down", "-v"], capture_output=True)
        run([*base, "up", "-d", "--wait", "--no-deps", "db"], capture_output=True)
        with (ROOT / "infra/postgres/bootstrap-roles.sql").open("rb") as roles:
            run(
                [
                    *base,
                    "exec",
                    "-T",
                    "db",
                    "psql",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-q",
                    "-U",
                    "pn_dev",
                    "-d",
                    "pn_sentinel",
                ],
                stdin=roles,
                capture_output=True,
            )
        dump = work / "database.dump"
        decrypt(
            identity, backup / "database.dump.age", dump, plain["database.dump.age"]
        )
        with dump.open("rb") as handle:
            run(
                [
                    *base,
                    "exec",
                    "-T",
                    "db",
                    "pg_restore",
                    "-U",
                    "pn_dev",
                    "-d",
                    "pn_sentinel",
                    "--exit-on-error",
                ],
                stdin=handle,
            )
        dump.unlink()
        archive = work / "artifacts.tar"
        decrypt(
            identity, backup / "artifacts.tar.age", archive, plain["artifacts.tar.age"]
        )
        store = work / "store"
        store.mkdir()
        run(["tar", "-x", "--no-same-owner", "-f", str(archive), "-C", str(store)])
        archive.unlink()
        after = fingerprint(base)
        problems = compare(before, after) + check_objects(store, after["artifacts"])
        elapsed = time.monotonic() - started
        return {
            "backup": manifest["id"],
            "schema_version": manifest["schema_version"],
            "tables": len(after["tables"]),
            "artifacts": len(after["artifacts"]),
            "audit_chains": len(after["audit"]),
            "global_stop": after["global_stop"],
            "engagements_stopped": sum(
                bool(v) for v in after["engagement_stops"].values()
            ),
            "elapsed_seconds": round(elapsed, 1),
            "within_rto": elapsed < RTO_SECONDS,
            "problems": problems,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if not keep:
            subprocess.run([*base, "down", "-v"], cwd=ROOT, capture_output=True)


CRASH_TABLE = "drill_crash_writes"


def _wait_for_writes(writer: subprocess.Popen[bytes], minimum: int) -> int:
    assert writer.stdout is not None
    pending = b""
    acknowledged = 0
    deadline = time.monotonic() + CRASH_ACK_TIMEOUT
    with selectors.DefaultSelector() as selector:
        selector.register(writer.stdout, selectors.EVENT_READ)
        while acknowledged < minimum:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise DrillError(
                    "inconclusive: timed out waiting for acknowledged writes"
                )
            chunk = os.read(writer.stdout.fileno(), 4096)
            if not chunk:
                raise DrillError(
                    "inconclusive: writer exited before enough writes committed"
                )
            *lines, pending = (pending + chunk).split(b"\n")
            acknowledged += lines.count(b"INSERT 0 1")
    if writer.poll() is not None:
        raise DrillError("inconclusive: writer exited before the simulated crash")
    return acknowledged


def crash(writes: int = 3000) -> dict[str, Any]:
    """Needs the drill stack running (restore --keep)."""
    if writes < 10:
        raise DrillError("crash drill needs at least ten writes")
    base = drill_compose()
    before = fingerprint(base)
    container = (
        run([*base, "ps", "-q", "db"], capture_output=True).stdout.decode().strip()
    )
    if not container:
        raise DrillError("drill database is not running")
    psql(base, f"CREATE TABLE IF NOT EXISTS public.{CRASH_TABLE} (n int PRIMARY KEY)")
    psql(base, f"TRUNCATE public.{CRASH_TABLE}")
    # One autocommit INSERT per line; psql prints INSERT 0 1 after each commit.
    # Paced so the kill lands while commits are still arriving.
    script = "".join(
        f"INSERT INTO public.{CRASH_TABLE} VALUES ({n}); SELECT pg_sleep(0.005);\n"
        for n in range(writes)
    )
    script += "SELECT pg_sleep(30);\n"
    with tempfile.TemporaryFile() as input_file:
        input_file.write(script.encode())
        input_file.seek(0)
        with subprocess.Popen(
            [
                *base,
                "exec",
                "-T",
                "db",
                "psql",
                "-X",
                "-U",
                "pn_dev",
                "-d",
                "pn_sentinel",
                "-v",
                "ON_ERROR_STOP=1",
            ],
            cwd=ROOT,
            stdin=input_file,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as writer:
            try:
                acknowledged = _wait_for_writes(writer, writes // 10)
                run(
                    ["docker", "kill", "--signal", "KILL", container],
                    capture_output=True,
                )
            finally:
                if writer.poll() is None:
                    writer.kill()
    run([*base, "up", "-d", "--wait", "--no-deps", "db"], capture_output=True)
    survived = int(psql(base, f"SELECT count(*) FROM public.{CRASH_TABLE}"))
    gaps = int(
        psql(
            base,
            f"SELECT count(*) FROM generate_series(0, {survived} - 1) g "
            f"WHERE g NOT IN (SELECT n FROM public.{CRASH_TABLE})",
        )
    )
    psql(base, f"DROP TABLE public.{CRASH_TABLE}")
    after = fingerprint(base)
    problems = compare(before, after)
    if survived < acknowledged:
        problems.append(f"lost acknowledged commits: {acknowledged - survived}")
    if gaps:
        problems.append("committed writes are not a prefix")
    if survived >= writes:
        problems.append("inconclusive: the kill landed after every write finished")
    return {
        "acknowledged_before_kill": acknowledged,
        "present_after_restart": survived,
        "problems": problems,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m apps.ops.drill")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fingerprint")
    rest = commands.add_parser("restore")
    rest.add_argument("--backup", type=Path, required=True)
    rest.add_argument("--identity", type=Path, required=True)
    rest.add_argument("--before", type=Path, required=True)
    rest.add_argument("--keep", action="store_true")
    commands.add_parser("crash")
    args = parser.parse_args(argv)
    try:
        if args.command == "fingerprint":
            print(json.dumps(fingerprint(compose()), indent=1, sort_keys=True))
            return 0
        if args.command == "restore":
            before = json.loads(args.before.read_text(encoding="utf-8"))
            report = restore(args.backup, args.identity, before, args.keep)
        else:
            report = crash()
    except DrillError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=1, sort_keys=True))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
