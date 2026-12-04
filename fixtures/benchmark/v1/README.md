# Synthetic benchmark fixture v1 (M7-11)

`imports/nmap-250.xml` is 250 hosts (192.0.2.1-192.0.2.250, documentation range) with 1,134 ports and `hostNNN.example.test` names. It is generated deterministically by `scripts/make-benchmark-fixture.py` (seeded): rerun the script and compare with `cmp`. `SHA256SUMS` pins the bytes. No real host was scanned. Results are in `docs/release/BENCHMARK.md`.
