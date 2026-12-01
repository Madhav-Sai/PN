# Synthetic Nmap XML fixture v1

Fabricated `nmap -sV -oX` output for regression tests. It uses only documentation addresses (192.0.2.0/24, 198.51.100.0/24, 2001:db8::/32), the reserved `example.test` domain and a documentation MAC address. No real host was scanned.

`imports/nmap-scan.xml` covers an IPv4 host with closed, open and open|filtered ports and two hostnames, a host that is down, an IPv6 host, and a host outside the synthetic scope. `expected.json` lists the parsed hosts and observations. `SHA256SUMS` pins the original bytes.
