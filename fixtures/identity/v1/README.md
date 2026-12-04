# Asset identity fixtures (P-03)

Two synthetic Nmap scans of the same small network, a day apart. Imported into two engagements of one organization, they must give:

| Case | Input | Expected |
|---|---|---|
| Same IP, two engagements | `192.0.2.40` in both engagements | One asset per engagement. Nothing links them: no shared asset, alias or relationship crosses an engagement, so none can cross a tenant |
| Changing address | MAC `00:00:5E:00:53:40` on `.40`, then on `.42` | Two assets, linked by a `shared_mac` relationship (high confidence). They are never merged: the analyst decides |
| Alias | `files.example.test` on `.40` and on the IPv6 address | `shared_hostname` relationship (medium confidence) |
| Non-canonical IPv6 | `2001:DB8:0:0:0:0:0:40` | Stored as `2001:db8::40` |
| IPv4-mapped IPv6 | `::ffff:192.0.2.41`, later `192.0.2.41` | One asset `192.0.2.41`, never a second IPv6 identity |
| Conflicting fingerprints | 443/tcp is `Example Web 2.4`, then `Other Proxy 1.9` | One service with both labels, shown as a conflict. Neither label silently wins |

Checked by `integration_tests/test_membership_access.py::test_p03_asset_identity_reconciliation`.
