# Synthetic Greenbone report fixture v1

Fabricated Greenbone (GVM 22.4) XML report, in the nested `<report><report>` shape the XML report format downloads, for regression tests. It uses only documentation addresses, the reserved `example.test` domain, a documentation MAC address, made-up NVT OIDs ending 900001–900005 and CVE-2026-0001. No real host was scanned and no real Greenbone output was copied.

`imports/greenbone-report.xml` covers an in-scope host with a `general/tcp` (host-level) result and hostname and MAC details, an excluded host with no results, a host outside the synthetic scope, and an IPv6 host. Descriptions and NVT tags carry `CANARY-` strings that must never appear in parser output. `expected.json` lists the parsed hosts and observations. `SHA256SUMS` pins the original bytes.
