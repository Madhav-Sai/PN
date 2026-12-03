# Synthetic Nessus v2 fixture v1

Fabricated `NessusClientData_v2` export (the `.nessus` format) for regression tests. It uses only documentation addresses (192.0.2.0/24, 198.51.100.0/24, 2001:db8::/32), the reserved `example.test` domain, a documentation MAC address and made-up plugin IDs 900001–900004 and CVE-2026-0001/0002. No real host was scanned and no real Nessus output was copied.

`imports/nessus-scan.nessus` covers an in-scope host with a port-0 (host-level) item, an unconfirmed service name (`snmp?`), CVEs and CVSS scores; an excluded host; a host identified only by the `ReportHost name` attribute and outside the synthetic scope; and an IPv6 host. Plugin output, descriptions and solutions carry `CANARY-` strings that must never appear in parser output. `expected.json` lists the parsed hosts and observations. `SHA256SUMS` pins the original bytes.
