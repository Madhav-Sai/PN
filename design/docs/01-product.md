# 01 — Product definition and requirements

## Vision
Build the intelligence layer above existing security tooling. Provide an IP, CIDR, approved domain or application URL; attach documented authorization and scope; receive a continuously updated review plan, evidence-grounded findings, coverage and a reviewed report. Red-team engagements are supported as objective-based planning, evidence correlation and detection/coverage analysis, not automated compromise.

## Users and rights
| Role | Permissions |
|---|---|
| Organization owner | Tenant configuration, role assignment, retention; no implied access to other tenants |
| Engagement lead | Scope, approvals, stop, final report sign-off |
| Analyst | Import artifacts, conduct manual tests outside platform, review observations, propose tasks and findings |
| Reviewer | Review evidence, disposition findings, approve report; cannot alter raw evidence |
| Read-only client | Explicitly shared final report/selected remediation items only |
| Worker | Short-lived service identity, one job, narrow artifact access; cannot change authorization |
| AI agent | No independent identity privileges; structured recommendations only |

## User journey
1. Create organization and engagement. Choose network, web, API, AD, cloud, mobile, combined or red-team review.
2. Enter targets, allowed boundaries, explicit exclusions, authorization reference, time window, contacts, permitted activities and data policy. Save as draft; separate lead review activates revision.
3. Generate versioned checklist with applicable controls. Start using synthetic mode, import-only copilot or approved read-only analysis.
4. Import inventory, tool exports and notes. Parser validates data and records provenance. Planner suggests relevant review tasks and missing evidence; scope gateway checks every job.
5. Review live activity, pause, cancel, prioritize, mark blocked or not applicable with reason. Analyst performs manual testing separately if necessary; imports evidence.
6. Deduplicate findings, check applicability, attach evidence, calculate severity deterministically, request reviewer decision.
7. Inspect coverage, limitations and open tasks. Generate draft and export to SysReptor/Markdown; lead signs off. Freeze report snapshot; maintain amendment history.
8. Retest against new evidence; preserve original finding and record disposition independently.

## Functional requirements
- FR-01: multi-tenant organizations, invitations, login, MFA via identity provider, engagement-specific permissions.
- FR-02: target and rules-of-engagement management with revisions, authorization expiry, deny-by-default scope, exclusions and emergency stop.
- FR-03: upload structured or raw evidence; validate, hash, store immutable original, separately redact and parse; no implicit execution.
- FR-04: inventory with asset aliases, services, relationships and confidence/source timestamps; manual correction with history.
- FR-05: durable orchestration, planner, bounded tasks, review/approval workflow, restart recovery and live status.
- FR-06: model gateway with local-first policy, schema validation, provider budget, model configuration and run metadata.
- FR-07: versioned knowledge base, cited claims, applicability analysis, contradiction handling and knowledge provenance.
- FR-08: methodology tracking with evidence-backed completion, not-applicable rationale and transparent exclusions.
- FR-09: finding lifecycle, deduplication, analyst confirmation, severity vector and remediation.
- FR-10: evidence and reporting workspace, draft export, reviewed final snapshot, retest history.
- FR-11: audit log, usage/cost dashboard, stop controls, backup/restore, configuration diagnostics.
- FR-12: plugin import contracts and future extension compatibility; no arbitrary shell or model-generated executable tools.

## Modes
| Mode | Meaning |
|---|---|
| Simulation | Synthetic fixtures only; no target network access; default for development |
| Copilot | Analyze imported artifacts; analyst operates external testing tools |
| Supervised | Agent proposes bounded internal tasks; approval is required as policy dictates |
| Controlled | Preapproved analysis/import/retrieval/report drafting jobs run within enforced budgets and scope |

## MVP and later releases
MVP: single local deployment, tenant-safe foundation, network VAPT fixture/import pipeline, assets/services, local AI triage, evidence, coverage, approvals, Markdown report. V1: SysReptor draft integration, web/API imports, retests, optional cloud model. V2: AD/cloud/mobile imports, asset relationship graph, red-team planning and detection review. V3: enterprise identity, isolated distributed workers, governance, customer-controlled deployment. Avoid a marketplace, custom model training, Kubernetes and billing infrastructure until product demand is demonstrated.

## Nonfunctional requirements (initial targets)
Zero unauthorized actions or cross-tenant reads in test suite; 100% confirmed findings link evidence and a reviewer; no hidden cloud fallback. Initial dashboard p95 under 2 seconds for 250 assets on measured reference hardware (excluding AI jobs). Long work asynchronous inside the application with bounded concurrency, durable status and resumability. Accessibility: keyboard navigation, semantic controls, contrast and responsive layout. Logs omit secrets; no retention beyond approved policy.

## Success criteria
A new developer can run a fixture demo; an analyst can create an approved engagement, import a scan export, identify and reject an unsupported issue, approve a supported finding, see honest coverage, restart mid-run, and produce a reviewed report without a paid AI subscription. Real deployment requires independent security testing and client authorization.
