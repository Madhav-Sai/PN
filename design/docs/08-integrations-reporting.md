# 08 — Integration and professional reporting

## Adapter registry
Each adapter declares name/version, supported formats, input schema, output schema, resource limits, data classification, required permissions, allowed job types, parser provenance and test fixtures. All inputs validated; reject unknown formats rather than guess. Adapters import outputs from independently operated authorized tools. No arbitrary command strings, model-created scripts or open-ended tool plugins.

| Priority | Adapter | Scope |
|---|---|---|
| P0 | Synthetic fixture | Deterministic local demo and regression |
| P0 | Nmap XML | Import host/service observations; disable XML external entities |
| P0 | Manual evidence | Text, screenshots, sanitized structured observations |
| P1 | ScanRunner | Inspect existing repo/output format; implement versioned export adapter |
| P1 | Nessus / Greenbone | Import findings, identifiers, affected assets, confidence |
| P1 | SysReptor | Approved draft export, mapping and reconciliation |
| P2 | Burp / ZAP | Sanitized report import; preserve issue IDs |
| P2 | OpenAPI | Schema inventory and control review |
| P3 | BloodHound / PingCastle | Approved graph/configuration imports |
| P3 | Prowler / ScoutSuite | Cloud configuration report import |
| P3 | Trivy / Semgrep | Dependency/code findings import |
| P3 | DefectDojo | Optional reviewed finding synchronization |

ScanRunner's actual code/export capabilities have not been inspected. Begin with an adapter contract and test fixtures; do not assume CLI flags, output format or implementation. Add a compatibility manifest and parser regression test per supported version. For malformed/truncated exports retain original and error details; never silently mark scan complete.

## Report engine
Data snapshot contains engagement objective, scope revision, authorized assessment dates, methodology/version, limitations, covered/uncovered assets, reviewed findings, severity distribution, remediation guidance and evidence references. Draft narrative is generated from snapshot; factual claims must link finding/evidence IDs. Severity counts, tables, affected assets and dates are deterministic. Report QA checks missing refs, contradictions, placeholders, secrets, unsupported claims, duplicates, spelling and inconsistent scores. Human approval is required before final export.

### Finding template
- Finding ID, title, affected assets/components, status, CWE/CVE if applicable.
- Severity, CVSS vector/version and business priority rationale.
- Description: observed issue and context, not generic fabricated detail.
- Evidence: exact IDs, source/locator, observed time, redacted screenshot or transcript supplied by analyst.
- Impact: demonstrated vs potential clearly distinguished.
- Remediation: specific control change and authoritative source when available.
- Retest: method summary, new evidence, disposition and date.

### Deliverables
Executive summary (business impact and priorities); technical report; remediation tracker CSV; asset inventory CSV; coverage matrix; optional evidence bundle with manifest and checksums; separate retest report. Start with Markdown and CSV. PDF via report system after template QA. Final reports immutable revision; corrections create amended revision with reviewer and reason. No fabricated exploit proof or cleanup verification.

## SysReptor integration
Inspect deployed SysReptor version and current API/auth documentation; map project design custom fields to internal schema. Use dedicated scoped credential stored outside model; allowlisted URL, TLS and explicit approval. Implement dry-run mapping preview, test connection, create/update draft records, preserve external IDs, reconcile on retry, record field-level conflicts and manual intervention. Never overwrite analyst edits silently. No automatic publish. Test against disposable project and confirm export contains intended findings and evidence only. Provide Markdown fallback if integration unavailable. Verify community/commercial feature availability and licensing at implementation.
