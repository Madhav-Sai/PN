# Nessus and Greenbone report imports (M8-01)

Status: **built against synthetic fixtures only.** Neither adapter has been checked against a real Nessus or Greenbone export. Before a client engagement relies on either, export a report from a lab scan, sanitize it, add it as a versioned fixture (`fixtures/nessus/v2`, `fixtures/greenbone/v2`), and record the scanner version here. PN Sentinel imports scanner *reports*; it never runs Nessus, Greenbone or any scanner.

| Adapter | Upload as | Accepts |
|---|---|---|
| `nessus_v2` | `application/xml` or `text/xml` | A `.nessus` export (`NessusClientData_v2`), one `Report` |
| `greenbone_xml` | `application/xml` or `text/xml` | A GVM report in the XML report format (`<report><report>…`), or a raw GMP `<get_reports_response>` |

## What is imported

- **Hosts:** address (Nessus `host-ip`, else the `ReportHost` name when it is an IP address; Greenbone `host/ip`), host names (Nessus `host-fqdn`/`hostname`; Greenbone `hostname` details and result host names), the first valid MAC address, and the scan start time. Host names and MAC addresses become asset aliases.
- **Observations:** one per Nessus report item or Greenbone result, on its endpoint. Results with no port (Nessus port 0, Greenbone `general/*` and `package`) go on the host's `ip/0` endpoint. Each carries the scanner's own claim as attributes: plugin ID or NVT OID, name, family, scanner severity, CVSS score(s), CVEs and (Greenbone) quality of detection. The observation ID is `address-protocol-port-plugin` (or OID). Host-level results keep the scanner's own label, for example `192.0.2.10-ip-0-general.tcp-<oid>` or `192.0.2.10-ip-0-udp-<plugin>`, and the original port string is kept as `scanner_port`. A check the scanner reports more than once on one endpoint keeps every result: the repeats get `~2`, `~3` and so on, in document order. Re-importing the same report gives the same IDs. Greenbone's `False Positive` threat is imported as `scanner_severity: false_positive`, which records the scanner's own override. A Greenbone result with an empty port is treated as host-level.
- **Not read at all:** plugin output, descriptions, solutions, NVT tags and insight text, policies and preferences. These copy text from the target and can contain credentials or client data, so the parser never collects them.

A scanner result is evidence for a person to review, not a finding. Severity stays the scanner's claim (`scanner_severity`) until an analyst links the evidence to a finding and scores it.

## Completeness

- Nessus: complete only when every host recorded its own end (`HOST_END` or `HOST_END_TIMESTAMP`). An export of a stopped scan is imported but marked incomplete.
- Greenbone: complete only when `scan_run_status` is `Done` **and** `result_count` shows nothing was left out: `full` equals `filtered`, and both equal the number of results in the file. A download with a filter (QoD, severity, row limit) or a single page of results is imported but marked incomplete. When exporting from GSA, clear the filter (`rows=-1 min_qod=0`, all severities) first.

## Scope

The import never changes the approved scope. Each address is classified by the database against the approved scope revision exactly as for Nmap: in scope, excluded or out of scope, with out-of-scope and excluded assets held for review.

## Safety limits (parser runs in the isolated, network-less worker)

Any DOCTYPE is refused for Nessus and Greenbone (neither format uses one; Burp is the one exception, below), so no entities, external DTDs or notations. Depth at most 32, at most 2,000,000 elements, attributes at most 1,024 characters, collected text at most 4,096 characters per element (only the fields listed above are collected, so long certificates or banners in other host details are skipped, not refused), at most 65,536 hosts, 1,000,000 results and 64 CVEs per result. Errors name the rule and the element path, never the input text.

## Compatibility matrix (P-09)

Defined in `packages/domain/compatibility.py` and checked on every import against the version the file itself states.

| Adapter | Tested (fixtures) | Accepted, untested | Refused as unsupported |
|---|---|---|---|
| `nmap_xml` | Nmap 7.95 | other 7.x | any other version, or none stated |
| `scanrunner` | ScanRunner 1.7.3 with Nmap 7.95 | Nmap 7.x inside | any other Nmap version inside |
| `nessus_v2` | none: a `.nessus` export states no Nessus version | every export | none |
| `greenbone_xml` | GVM 22.4 | other 22.x, or no version stated | any other version |
| `burp_xml` | none: no real export has been checked | any `20xx` version, or none stated | any other version |
| `synthetic_network_v1` | schema v1 | none | other schema versions (contract) |

What happens to a file:

| Case | Result |
|---|---|
| Tested version | Imported |
| Untested version in the accepted range | Imported. The import attempt and the audit event say `UNTESTED`, so a reviewer knows the parser has not been checked against that version |
| Version outside the range, or another tool's format (for example a Nessus file sent to the Nmap adapter) | Nothing is imported. The evidence **stays quarantined** (attempt outcome `unsupported`), so it can be imported with the right adapter |
| Malformed or truncated file | Rejected. Nothing is half-imported |
| Duplicate export | Imported as separate evidence. Assets and services are reused, never duplicated |
| Oversized upload | Refused at upload (413). It never reaches a parser |

To support a new version, add a sanitized fixture for it and list the version as tested.


## Burp Suite issue exports (M8-02)

Export in Burp with **Report selected issues → XML**. Leave "Base64-encode requests and responses" either way: requests and responses are never read.

**What is imported:** one observation per issue, keeping Burp's serial number as the source issue ID, on the issue host's IP address and port (from the host URL; 443 for https and 80 for http when no port is given), with the issue type number, issue name, severity (High, Medium, Low, Information), confidence (Certain, Firm, Tentative) and the path, only when it is an ordinary route. The query string and fragment are removed and percent-encoding is decoded. The path is then left out entirely if any segment has characters other than letters, digits, `.`, `_`, `~` and `-`; is 20 characters or longer; is 16 or longer and mixes letters and digits; or contains a word such as `pass`, `token`, `secret`, `session` or `key`; or is a run of 12 or more digits (card or account numbers) or shaped like a US social security number. Short password-like words or user names in a path can still be kept: no rule can tell them from page names, so treat imported paths as client data. Reset tokens, keys and passwords in URLs are dropped this way: the isolated parser cannot run the redactor, so it keeps less rather than risk storing a credential. The host URL's name becomes a hostname alias of the asset. Requests, responses, backgrounds, issue details and remediation text are never read, so captured cookies, tokens and credentials cannot reach the inventory.

**Issues without an IP:** Burp leaves the `ip` attribute empty when it could not resolve the host. Such an issue cannot be placed on an asset, so it is skipped and the import is marked incomplete. Resolve the host in Burp and export again.

**DTD:** Burp exports start with an inline DTD of element and attribute declarations. The reader accepts that on the `issues` root only. An external DTD, and any entity or notation declaration, is still refused. The other scanner readers (Nmap, Nessus and Greenbone) treat a Burp file as another tool's format, so it stays quarantined for the right adapter.

**Not yet checked against a real Burp export.** The fixture is written from the published structure. Before relying on it, import one real export from your Burp version and compare the counts with Burp's issue list.

## OWASP ZAP: not supported (owner decision needed)

ZAP reports identify sites by host name and port only, never by IP address. PN Sentinel's assets are IP addresses, checked against the approved scope by address. Importing ZAP would need host-name assets and host-name scope matching: a data-model and scope-policy change that needs the owner's approval. Until then, a ZAP file sent to any adapter is refused or stays quarantined, and nothing is imported.
