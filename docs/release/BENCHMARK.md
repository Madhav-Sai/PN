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
