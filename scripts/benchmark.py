"""M7-11 benchmark: import the 250-asset fixture and time the dashboard reads.

Development and staging only. Run inside the API container of the local staging
stack (it signs in by creating a session for the demo lead directly in the auth
store, so it never ships in the image):

    docker compose -p pn-sentinel-staging -f compose.yaml \
        -f infra/staging-local/compose.yaml run --rm --no-deps -T \
        -v "$PWD/scripts:/bench:ro" -v "$PWD/fixtures/benchmark:/fixture:ro" \
        api python /bench/benchmark.py --subject <demo lead subject>

Prints one JSON report: import time, per-endpoint latency (p50/p95/max) for single
requests and under concurrency, and throughput. Requests go straight to the API
(http://api:8000), so TLS and browser time are not included.
"""

import argparse
import json
import statistics
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from packages.auth.store import AuthStore
from packages.database.connection import database_url
from packages.database.roles import restricted_engine

API = "http://api:8000"
ORIGIN = "https://sentinel.localhost:8443"
ISSUER = "https://idp.localhost:8443/dex"


class Client:
    def __init__(self, token: str, csrf: str) -> None:
        self.cookie = f"__Host-pn-session={token}; __Host-pn-csrf={csrf}"
        self.csrf = csrf
        self.org: str | None = None

    def call(
        self,
        method: str,
        path: str,
        body: object = None,
        raw: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, object, float]:
        sent = {"Cookie": self.cookie, "Accept": "application/json"}
        if self.org:
            sent["X-Organization-ID"] = self.org
        if method != "GET":
            sent.update(
                {
                    "Origin": ORIGIN,
                    "X-CSRF-Token": self.csrf,
                    "Idempotency-Key": f"bench-{uuid.uuid4()}",
                }
            )
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            sent["Content-Type"] = "application/json"
        sent.update(headers or {})
        request = urllib.request.Request(
            API + path, data=data, method=method, headers=sent
        )
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=900) as response:
                payload = response.read()
                status = response.status
        except urllib.error.HTTPError as error:
            payload, status = error.read(), error.code
        elapsed = (time.perf_counter() - started) * 1000
        try:
            parsed: object = json.loads(payload) if payload else None
        except ValueError:
            parsed = None
        return status, parsed, elapsed


def must(result: tuple[int, object, float], expected: int, what: str) -> object:
    status, body, _ = result
    if status != expected:
        raise SystemExit(f"{what}: HTTP {status} {str(body)[:300]}")
    return body


def summary(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    return {
        "n": len(ordered),
        "p50_ms": round(statistics.median(ordered), 1),
        "p95_ms": round(ordered[max(0, int(len(ordered) * 0.95) - 1)], 1),
        "max_ms": round(ordered[-1], 1),
    }


def disk_use() -> dict[str, object]:
    """Database size after import; evidence files are measured on the host with
    `du` (docs/release/BENCHMARK.md), since this container cannot see them."""
    engine = restricted_engine(database_url(), "sentinel_runtime")
    try:
        with engine.connect() as connection:
            size = connection.exec_driver_sql(
                "SELECT pg_database_size(current_database())"
            ).scalar_one()
    except Exception as error:  # noqa: BLE001 - report, never fail the run
        return {"database_bytes": None, "error": type(error).__name__}
    finally:
        engine.dispose()
    return {"database_bytes": int(size)}


def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("--subject", required=True)
    options.add_argument(
        "--fixture", type=Path, default=Path("/fixture/v1/imports/nmap-250.xml")
    )
    options.add_argument("--rounds", type=int, default=40)
    options.add_argument("--threads", type=int, default=10)
    args = options.parse_args()

    store = AuthStore(
        restricted_engine(database_url("AUTH_DATABASE_URL"), "sentinel_auth")
    )
    session = store.create_session(ISSUER, args.subject)
    if session is None:
        raise SystemExit("the demo lead is not provisioned")
    client = Client(*session)
    orgs = must(client.call("GET", "/v1/organizations"), 200, "organizations")
    assert isinstance(orgs, list)
    client.org = orgs[0]["id"]

    engagement = must(
        client.call(
            "POST", "/v1/engagements", {"name": f"Benchmark {uuid.uuid4().hex[:6]}"}
        ),
        201,
        "engagement",
    )
    assert isinstance(engagement, dict)
    now = datetime.now(UTC)
    scope = must(
        client.call(
            "POST",
            f"/v1/engagements/{engagement['id']}/scope-revisions",
            {
                "authorization_reference": "SOW-BENCH-1",
                "emergency_contact": "Benchmark lead",
                "client_authorizer": "Synthetic client CISO",
                "authorization_signed_at": "2026-11-01T00:00:00Z",
                "starts_at": (now - timedelta(hours=1)).isoformat(),
                "expires_at": (now + timedelta(days=1)).isoformat(),
                # P-14: fixtures above 250 assets use 2001:db8::1-ffff.
                "targets": ["192.0.2.0/24", "2001:db8::/112"],
                "allowed_activities": ["evidence_import", "local_analysis"],
                "retention_days": 30,
            },
        ),
        201,
        "scope",
    )
    assert isinstance(scope, dict)
    must(
        client.call("POST", f"/v1/scope-revisions/{scope['id']}/approval"),
        200,
        "approve",
    )

    data = args.fixture.read_bytes()
    started = time.perf_counter()
    artifact = must(
        client.call(
            "POST",
            f"/v1/engagements/{engagement['id']}/artifacts",
            raw=data,
            headers={
                "Content-Type": "application/xml",
                "X-Artifact-Name": args.fixture.name,
            },
        ),
        201,
        "upload",
    )
    uploaded = time.perf_counter()
    assert isinstance(artifact, dict)
    imported = must(
        client.call(
            "POST", f"/v1/artifacts/{artifact['id']}/imports", {"adapter": "nmap_xml"}
        ),
        200,
        "import",
    )
    finished = time.perf_counter()
    synced = client.call("POST", f"/v1/engagements/{engagement['id']}/checks/sync")

    eid = engagement["id"]
    reads = {
        "engagements": "/v1/engagements",
        "engagement": f"/v1/engagements/{eid}",
        "assets_page": f"/v1/engagements/{eid}/assets?limit=50",
        "assets_max": f"/v1/engagements/{eid}/assets?limit=200",
        "checks": f"/v1/engagements/{eid}/checks",
        "coverage": f"/v1/engagements/{eid}/coverage",
        "findings": f"/v1/engagements/{eid}/findings",
        "artifacts": f"/v1/engagements/{eid}/artifacts",
    }
    for path in reads.values():  # Warm up, and check each read works.
        must(client.call("GET", path), 200, path)

    single: dict[str, list[float]] = {name: [] for name in reads}
    for _ in range(args.rounds):
        for name, path in reads.items():
            single[name].append(client.call("GET", path)[2])

    concurrent: dict[str, list[float]] = {name: [] for name in reads}
    errors = [0]
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(max(1, args.rounds // 4)):
            for name, path in reads.items():
                status, _, elapsed = client.call("GET", path)
                with lock:
                    concurrent[name].append(elapsed)
                    errors[0] += status != 200

    began = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(args.threads)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    span = time.perf_counter() - began
    total = sum(len(v) for v in concurrent.values())

    report = {
        "fixture": {
            "name": args.fixture.name,
            "bytes": len(data),
            "hosts": data.count(b"<host "),
        },
        # P-14: per-asset import throughput and disk use after import.
        "throughput_assets_per_second": round(
            data.count(b"<host ") / max(finished - uploaded, 1e-9), 1
        ),
        "disk": disk_use(),
        "import": {
            "upload_ms": round((uploaded - started) * 1000, 1),
            "parse_and_store_ms": round((finished - uploaded) * 1000, 1),
            "result": imported,
            "checks_sync_status": synced[0],
            "checks_sync_ms": round(synced[2], 1),
        },
        "single_client": {name: summary(v) for name, v in single.items()},
        "concurrent": {
            "threads": args.threads,
            "requests": total,
            "errors": errors[0],
            "seconds": round(span, 2),
            "requests_per_second": round(total / span, 1),
            "latency": {name: summary(v) for name, v in concurrent.items()},
        },
    }
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
