# Nessus and Greenbone report imports (M8-01)

Status: **built against synthetic fixtures only.** Neither adapter has been checked against a real Nessus or Greenbone export. Before a client engagement relies on either, export a report from a lab scan, sanitize it, add it as a versioned fixture (`fixtures/nessus/v2`, `fixtures/greenbone/v2`), and record the scanner version here. PN Sentinel imports scanner *reports*; it never runs Nessus, Greenbone or any scanner.

| Adapter | Upload as | Accepts |
|---|---|---|
| `nessus_v2` | `application/xml` or `text/xml` | A `.nessus` export (`NessusClientData_v2`), one `Report` |
| `greenbone_xml` | `application/xml` or `text/xml` | A GVM report in the XML report format (`<report><report>…`), or a raw GMP `<get_reports_response>` |

## What is imported

- **Hosts:** address (Nessus `host-ip`, else the `ReportHost` name when it is an IP address; Greenbone `host/ip`), host names (Nessus `host-fqdn`/`hostname`; Greenbone `hostname` details and result host names), the first valid MAC address, and the scan start time. Host names and MAC addresses become asset aliases.
- **Observations:** one per Nessus report item or Greenbone result, on its endpoint. Results with no port (Nessus port 0, Greenbone `general/*` and `package`) go on the host's `ip/0` endpoint. Each carries the scanner's own claim as attributes: plugin ID or NVT OID, name, family, scanner severity, CVSS score(s), CVEs and (Greenbone) quality of detection. The observation ID is `address-protocol-port-plugin` (or OID), so re-importing the same report gives the same IDs.
- **Not read at all:** plugin output, descriptions, solutions, NVT tags and insight text, policies and preferences. These copy text from the target and can contain credentials or client data, so the parser never collects them.

A scanner result is evidence for a person to review, not a finding. Severity stays the scanner's claim (`scanner_severity`) until an analyst links the evidence to a finding and scores it.

## Completeness

- Nessus: complete only when every host recorded its own end (`HOST_END` or `HOST_END_TIMESTAMP`). An export of a stopped scan is imported but marked incomplete.
- Greenbone: complete only when `scan_run_status` is `Done`.

## Scope

The import never changes the approved scope. Each address is classified by the database against the approved scope revision exactly as for Nmap: in scope, excluded or out of scope, with out-of-scope and excluded assets held for review.

## Safety limits (parser runs in the isolated, network-less worker)

Any DOCTYPE is refused (neither format uses one), so no entities, external DTDs or notations. Depth at most 32, at most 2,000,000 elements, attributes at most 1,024 characters, collected text at most 4,096 characters per element, at most 65,536 hosts, 1,000,000 results and 64 CVEs per result. Errors name the rule and the element path, never the input text.
