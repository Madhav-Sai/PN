# Synthetic network fixture v1

The simulation covers two documentation-only addresses and an out-of-scope record. All observations are fabricated for regression tests. `engagement.json` records the fixture scope and local-only defaults. The two inputs in `imports/` carry their source, schema version and UTC observation time. `SHA256SUMS` pins the original input bytes.

| Input | Expected result |
|---|---|
| `network-summary.json` | Two approved assets and two HTTPS services. The IPv4 service keeps both observations. The out-of-scope record is quarantined. |
| `invalid-port.json` | Reject the artifact because the observation's port exceeds 65535. |
| `tls-configuration` | Draft a candidate from the synthetic configuration observation and require analyst review. |
| `tls-service-banner` | Request more evidence. The version label alone leaves applicability unresolved. |
| `ipv6-service` | Record inventory and leave configuration coverage unassessed. |

`expected.json` defines the results for later importer and review tests. Run `uv run --locked pytest tests/test_network_fixture.py` to check fixture integrity and consistency. Run `sha256sum -c SHA256SUMS` from this directory to check the original bytes.
