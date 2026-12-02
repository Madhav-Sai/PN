# TLS configuration review

Original PN Sentinel reference text for regression tests.

## Protocol versions

Services should accept only current TLS versions. A product version label alone does not show which protocol versions are enabled; confirm with a configuration export or a protocol test supplied by the analyst.

## Cipher suites

Prefer suites with forward secrecy and authenticated encryption. Record the evidence source for each conclusion.

## Evidence required

- Configuration export or analyst-supplied protocol test.
- Scope confirmation for the service.
