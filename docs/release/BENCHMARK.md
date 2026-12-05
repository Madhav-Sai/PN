# Benchmark: 250-asset fixture and concurrency (M7-11)

**Not reference hardware.** These numbers come from the development container: 4 vCPU and 15 GiB RAM, shared, with Docker inside it, running the local staging stack (`scripts/staging-local.sh`). Repeat them on the chosen server (M7-04) before quoting them to anyone. The product target (design/docs/01-product.md) is **dashboard p95 under 2 seconds for 250 assets, excluding AI jobs**.

## How to reproduce

```
python3 scripts/make-benchmark-fixture.py | cmp - fixtures/benchmark/v1/imports/nmap-250.xml
PN_BUILD_CA_FILE=... scripts/staging-local.sh up
docker compose -p pn-sentinel-staging -f compose.yaml -f infra/staging-local/compose.yaml \
  run --rm --no-deps -T -e PYTHONPATH=/app -e AUTH_DATABASE_URL_FILE=/run/staging/auth-url \
  -v "$PWD/scripts:/bench:ro" -v "$PWD/fixtures/benchmark:/fixture:ro" \
  api python /bench/benchmark.py --subject <demo lead subject>
```

The fixture is 250 hosts (192.0.2.1–250), 1,134 ports and 250 host names: 205 KB of Nmap XML, generated deterministically and pinned in `fixtures/benchmark/v1/SHA256SUMS`. The script times requests straight to the API, so TLS, Caddy and browser rendering are not included; the web pages call these same endpoints.

## Results (2026-12-04)

**Import.** Upload 41 ms. Parse in the isolated parser container plus storage: **6.9 s**, giving 250 assets, 1,134 observations, 250 aliases, complete. Methodology check sync: 2.4 s, 1,846 checks.

**Dashboard reads, one client, 40 rounds** (ms):

| Endpoint | p50 | p95 | max |
|---|---|---|---|
| Engagement list | 11 | 15 | 18 |
| Engagement | 10 | 16 | 22 |
| Assets, 50 per page | 12 | 17 | 20 |
| Assets, 200 per page (maximum) | 18 | 25 | 26 |
| Checks | 12 | 16 | 80 |
| Coverage | 1,278 | **1,503** | 1,555 |
| Findings | 8 | 11 | 13 |
| Evidence list | 9 | 12 | 13 |

**Coverage right after a large import.** The coverage numbers above are from the first minute after the import, before PostgreSQL's autovacuum had analyzed the 1,846 new check rows. Measured again afterwards on the same engagement, coverage took **42–56 ms**. Both are within the target. To shorten the slow window on the real server, set a shorter autovacuum interval, for example `autovacuum_naptime = 15s`. Alternatively the operator can run `ANALYZE` after large imports; the application role cannot.

**Ten concurrent clients**, 800 requests over the eight endpoints:
- 82 requests per second, 0 errors.
- Every endpoint's p95 was between 147 and 288 ms; the worst was coverage at 288 ms.

**Memory** after the run (`docker stats`):

| Container | Memory |
|---|---|
| API | 94 MiB |
| Database | 71 MiB |
| Web | 54 MiB |
| Caddy | 14 MiB |
| Parser | 13 MiB |
| Dex | 8 MiB |

The database is 14 MB.

**Queue.** Evidence parsing runs one job at a time in the parser container. Parsing 250 hosts took 0.44 s of the 6.9 s import; the rest is storing and classifying assets and observations in one transaction.

## Not measured

- **Model throughput and latency.** No local model runtime or GPU is available here (M4-03 and M4-04 are blocked on owner hardware). Model-assisted work is optional; without a model the product runs rule-only, and the numbers above exclude AI jobs, as the target does.
- **Real hardware, TLS and browser time.** These need the M7-04 server.
- **Larger or more concurrent loads.** Not measured.

## Defect found by this benchmark

**Evidence imports never worked in the built images.**
- The API created spool job directories under its umask (022). That removed group write, so the parser (another user) could not claim them, and every import timed out after 120 s.
- Fixing the mode also cleared the setgid bit, which made the files unreadable to the parser. The final fix keeps `2770` directories and `0640` files on both sides.
- All earlier tests ran as one user, so none could catch it. The staging smoke test now imports evidence through the real containers.

## Scale: 250, 1,200 and 5,000 assets (P-14, 2026-12-05)

**Not the real server.** Measured on the development container: 4 vCPU and 15 GiB RAM, shared, with Docker inside it, running the local staging stack, starting from an empty database. P-14 asks for these numbers on the actual hardware. Repeat this section on DEVIL during installation (M7-04) and record both sets.

Fixtures: `python3 scripts/make-benchmark-fixture.py --assets N`. Up to 250 assets the generator uses 192.0.2.0/24; above that it uses 2001:db8::/112. The output is deterministic: SHA-256 `448632aa…71d4d` for 1,200 assets and `9b5169c8…750cd` for 5,000. Run it with `benchmark.py --fixture /fixture/nmap-N.xml --rounds 20`. Memory was sampled every 2 s with `docker stats`, so short peaks can be missed.

| Assets | Observations | Import (parse + store) | Rate | Check sync | Database size | Peak memory (db / api) |
|---|---|---|---|---|---|---|
| 250 | 1,134 | 7.7 s | 32 assets/s | 2.8 s | 57 MB | 352 MiB / 143 MiB |
| 1,200 | 5,367 | 31.2 s | 38 assets/s | 12.8 s | 67 MB | 218 MiB / 141 MiB |
| 5,000 | 22,569 | 132.6 s | 38 assets/s | 61.1 s | 141 MB | 1.25 GiB / 304 MiB |

The parser container stayed under 20 MiB.

**Dashboard reads, p95 in ms, one client:**

| Endpoint | 250 | 1,200 | 5,000 |
|---|---|---|---|
| Engagement | 16 | 17 | 19 |
| Assets, 50 per page | 74 | 62 | 307 |
| Assets, 200 per page | 195 | 232 | **3,204** |
| Checks | 20 | 18 | 22 |
| Coverage | 62 | 198 | **7,890** |
| Findings | 12 | 13 | 15 |

**Under 10 concurrent clients:** 64.9 requests per second at 250 assets, 49.1 at 1,200, and **2.3 at 5,000**. No errors at any size.

**Independent re-run (reviewer, same container class, renamed project, 2026-12-05).** 1,200 assets: import 27.1 s, coverage p95 150 ms, 76.8 requests per second. 5,000 assets: import 100.6 s, coverage p95 **1,028 ms**, 200-row asset page 371 ms, 21.8 requests per second, peak memory 437 MiB (db) and 243 MiB (api). These are better at every point.

Corrections to the table above:

- The database sizes accumulate across the three runs, which were made in the same database, one after another. They are not sizes from an empty database for each size.
- The 7.9 s coverage figure was most likely taken before autovacuum had refreshed the planner statistics. That is the effect the M7-11 section describes; whether ANALYZE had run was not recorded. The reviewer's 1.0 s at 5,000 assets is within the target, so "computed on every request" is not shown to be the cause.
- On DEVIL, run `ANALYZE` after the import, before measuring, and record that it ran.

**What this means:**

- **Import throughput is linear,** about 35 assets per second, but an import is a single synchronous request. At 5,000 assets it takes over 2 minutes, which can exceed a proxy's or browser's patience. Above about 1,000 assets, split the scan into several files, or make imports asynchronous first.
- **The 2-second dashboard target holds at 250 and 1,200 assets.** At 5,000 assets it held in the reviewer's run (coverage 1.0 s) but not in the first run (7.9 s, probably before ANALYZE). Treat 5,000 assets as the edge, and re-measure on DEVIL.
- **Queue latency** is not measured. Imports run synchronously through the parser service, and the worker queue (job outbox) carries no import work today.
- **A defect found and fixed by this benchmark.** `observations` had no index on `service_id`. Each import's per-service update scanned the whole table, and since 0065 it also ran the revoked-evidence policy on every row. A 250-asset import on a database that had seen a few imports no longer finished within 2 minutes. Migration 0072 adds the index.
