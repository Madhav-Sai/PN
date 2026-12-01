# 05 — Assessment workflows and methodology coverage

## Shared workflow
Approved engagement -> import inventory and evidence -> normalize -> determine applicable controls -> identify evidence gaps -> propose analyst review -> correlate observations -> review findings -> finalize coverage and report -> retest. Each methodology check has ID, version, category, applicability criteria, required evidence, analyst owner, status and limitations. No checklist item is complete just because a model says so. Imported artifacts are untrusted and never treated as commands.

## Network VAPT (first release)
- Inputs: approved asset list, Nmap XML or ScanRunner output exported by analyst, Nessus/Greenbone reports, TLS reports, authenticated configuration exports if permitted.
- Normalize addresses, hostnames, ports, protocol, service fingerprints, source timestamps and confidence. Reconcile conflicting service labels; retain both observations. Assets beyond scope are quarantined, not added to approved inventory.
- Review exposure, encryption, authentication configuration, patch applicability, unsupported software, segmentation evidence and management service exposure. Version-only matches remain candidates until sufficient configuration or vendor evidence supports applicability.
- Create coverage per asset and control. Track inaccessible/unassessed hosts explicitly. Review unique findings per affected configuration, grouping related instances with individual evidence.
- Outputs: inventory, service matrix, candidate findings, validated findings, limitations, remediation priorities and report.

## Web applications
- Inputs: sanitized Burp/ZAP exports, URL inventory, analyst HTTP transcripts and test notes, scope-approved architecture documentation.
- Review methodology coverage against a pinned OWASP WSTG release: configuration, identity, authentication, authorization, sessions, input handling, cryptography, business logic, browser security and API boundaries.
- Track role and application component for each manual test. Do not infer a control passed from absence of scanner results. Sensitive headers, cookies, tokens and personal data are redacted in derived evidence.
- Support manual evidence for controls that cannot be validated from passive artifacts. Preserve request/response source identifiers but never fabricate transcripts.

## API security
- Inputs: OpenAPI specification, approved endpoint list, sanitized traffic samples, gateway/configuration exports, analyst results.
- Inventory endpoint/method/version/authentication type and documented access role; detect missing descriptions and inconsistencies. Compare documented controls with supplied observations. Review authorization, authentication, resource usage, inventory, input handling, dependency and logging controls using a pinned API security checklist.
- Mark unobserved endpoints and roles as coverage gaps; no automatic endpoint requests or token reuse. Preserve evidence references and redaction.

## Active Directory
- Inputs: authorized BloodHound data exports, PingCastle reports, directory configuration reports, sanitized analyst notes. Treat directory identity information as confidential.
- Map users/groups/computers and documented permissions as graph relationships; summarize excessive permissions, administrative separation, stale identities, policy risks and remediation dependencies. Explain graph provenance and uncertainties.
- Track domain and forest coverage, export timestamps, collection limitations and identity redaction. No automatic credential collection, abuse, privilege escalation or lateral movement.

## Cloud, container and code
- Inputs: approved Prowler/ScoutSuite exports, inventory and IAM snapshots, Trivy/Grype/Semgrep output, infrastructure-as-code review findings.
- Review access policy, public exposure, storage encryption, logging, secrets handling, network boundaries, lifecycle and vulnerable dependencies. Record provider, account, region, resource ID and observation time. Do not request or retain cloud credentials in the model.
- Mark evidence freshness and configuration drift. Validate findings against official service guidance and deployment context.

## Mobile
- Inputs: approved mobile security reports, static analysis summaries, application metadata and analyst evidence. Track OS/platform and app version, review secure storage, authentication, network security, privacy, configuration and integrity controls using a pinned OWASP MAS checklist. Keep binaries in separate quarantine; no automatic execution or modification.

## Red-team planning / purple-team review
- Define objective, authorized assets, excluded activities, exercise window, stakeholders, communication and stop conditions. Record MITRE ATT&CK technique identifiers as metadata for documented manual activity, not automated attack instructions.
- Record exercise event IDs, timestamps, analyst notes, evidence links, expected detection and observed telemetry. Compare prevention/detection/response outcomes, missed alerts and evidence limitations. Produce objective achievement, control coverage, defensive recommendations and retest plan. Do not claim compromise or objective achievement without supplied evidence.

## Example single-IP engagement (synthetic)
Input: documentation-only address 192.0.2.10, synthetic fixture mode, approved mock scope. Import fixture containing one HTTPS service and a TLS configuration observation. Normalize into asset/service records. Generate a TLS policy review task. Compare against curated reference. If evidence explicitly shows a weak setting, draft candidate; if only a product version is present, mark needs evidence. Analyst confirms or rejects with reason; update coverage; draft report. No network packets are sent by this example.

## Coverage calculation
Applicable = total versioned checks minus approved not-applicable items. Completion = assessed pass + assessed fail divided by applicable checks. Blocked, pending and partial remain in denominator. If applicable is zero show N/A. Track assets covered independently from methodology coverage. Report confidence and limitations separately; never equate number of findings to assessment completeness.
