# 15 — Real-world engagement readiness

This supplement is mandatory before a client pilot. The product is an evidence-centered VAPT copilot: it imports results from independently operated, authorized tools and supports analyst-led validation. It does not launch target-facing scans, exploit chains or red-team operations. A single IP is an inventory identifier, not authorization or evidence of coverage.

## Cross-check of v2.0
The prior workflow is import-first, despite earlier conversational descriptions of active testing. Keep that boundary explicit in UI, API, marketing and coding-agent instructions. The archive verifier checks documentation integrity, not software behavior. No production accuracy or hardware capacity has been established.

## Operational lifecycle
1. Record client authorization, scope version, assessment dates, exclusions, retention and contacts.
2. Import independently collected artifacts; quarantine invalid or out-of-scope records.
3. Reconcile inventory and provenance; preserve contradictions.
4. Map applicable controls and record missing evidence without inferring a pass.
5. Draft findings, review applicability, require analyst confirmation and freeze report snapshot.
6. Deliver through approved channel, track remediation, import retest evidence and close under retention policy.

## Mandatory readiness checks

### P-01 — Engagement authorization and client acceptance
Require signed scope record, owner, expiry, permitted data handling and emergency contacts; expired or missing approval blocks release.

### P-02 — Evidence provenance and source trust
Distinguish analyst supplied, scanner supplied, vendor reference and AI inference; reject orphaned evidence and retain original timestamps.

### P-03 — Asset identity reconciliation
Fixtures cover duplicate IPs across engagements, changing addresses, aliases, IPv6 and conflicting fingerprints; no cross-tenant merges.

### P-04 — Assessment outcome semantics
Pass, fail, blocked, not assessed, inconclusive and not applicable are distinct; unreachable or missing data never implies pass.

### P-05 — Evidence freshness and drift
Stale or conflicting evidence triggers review; report snapshot pins observation times and reference versions.

### P-06 — Vendor applicability and patch ambiguity
Test backported patches, ambiguous versions and disabled features; version-only observations cannot become confirmed findings.

### P-07 — Manual validation workflow
Analyst records independently collected evidence, reviewer identity and limitations; model cannot approve its own finding.

### P-08 — Severity and business context
Deterministic CVSS calculation with versioned vectors; business priority separate; missing context visibly unknown.

### P-09 — Import compatibility matrix
Test supported tool versions and malformed, truncated, oversized and duplicate exports; quarantine unsupported formats.

### P-10 — Client confidentiality controls
Verify tenant isolation, redaction, retention, deletion, export permissions and no external model transmission by default.

### P-11 — Report traceability and limitations
Every confirmed finding resolves to immutable evidence and reviewer; report includes exclusions, inaccessible assets and coverage gaps.

### P-12 — Realistic evaluation dataset
Use consented deidentified historical evidence and independent labels; stratify by platform, severity and evidence quality; prevent train/test overlap.

### P-13 — Accuracy and uncertainty evaluation
Measure precision, recall, abstention, coverage and reviewer disagreement with sample sizes; no claims of universal accuracy.

### P-14 — Scale and resource benchmark
Measure import throughput, queue latency, memory and disk on actual hardware using synthetic datasets at 250, 1200 and 5000 assets.

### P-15 — Client pilot and operational runbook
Owner approves limited evidence-review pilot; document escalation, incident response, recovery, support and rollback.

### P-16 — Independent production acceptance
Separate reviewer verifies gates and actual test logs; unresolved high/critical platform risks block release; publish capability limitations.

## Release evidence
For each check retain test ID, fixture version, expected/actual result, reviewer, commit and timestamp. Report precision and recall with denominators and uncertainty; distinguish abstentions from errors. Pilot results must be reviewed by a qualified pentester. Never promise complete vulnerability discovery.

## External reference verification
Before implementing a connector or methodology, verify current official documentation, supported version, licensing and data handling. Record URL, version and verification date in DECISIONS.md. This supplement does not claim live vendor compatibility.
