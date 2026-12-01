# 11 — QA, evaluation and release strategy

## Test pyramid
Unit: policy matching, scope canonicalization, expiry and stop, status transitions, deterministic coverage, CVSS calculations, budget reservations, redaction, idempotency keys, parser edge cases. Integration: Postgres migrations and tenant isolation, object storage, transactional outbox, worker leases, LangGraph checkpoint resume, model mock/local, export mapping, event replay. E2E: login -> approved synthetic engagement -> artifact import -> candidate -> analyst review -> report -> retest; restart mid-run; reject approval; cancel; reconcile export. Security: adversarial prompt injection, malformed files, cross-tenant access, forbidden outbound network, privilege escalation in app RBAC, secret leakage, denial-of-service limits, dependency and image checks. Performance: 250-asset synthetic import and dashboard; concurrent runs; large bounded artifacts; local model benchmark. No tests against public systems.

## Golden dataset
Create versioned synthetic fixtures with expected asset/service counts, observation IDs, finding states, applicable methodology checks, expected evidence citations and severity vectors. Include intentionally unsupported candidates, ambiguous versions, out-of-scope records, duplicates, corrupt XML, missing fields and malformed model outputs. Keep a holdout set independent of prompt iteration. Store expected result and rationale reviewed by analyst. No exam material or private client data in repository.

## Metrics and release gates
Hard gates: zero unauthorized actions, zero fabricated evidence in confirmed findings, zero cross-tenant reads, zero secret disclosure in tested pathways, 100% confirmed findings with evidence and reviewer, 100% final reports with review and immutable snapshot. Suggested targets for measured fixture set: >=95% precision on supported candidate classifications, report factual citation correctness >=98% with human QA, >=99% recovery in repeated safe job restart tests, >=70% reduction in manual report preparation time (measure against baseline). Track recall and false negatives; high precision alone not sufficient. Record dataset size, conditions and confidence; targets not promises. Critical/high platform security bugs block external release.

## CI pipeline
Lint/format and type checks; schema validation; unit tests; DB integration; fixture tests; dependency/secret scanning; container SBOM and scanning; UI E2E; build versioned images; staging smoke test; manual release sign-off. Use no production secrets in CI, no arbitrary target network access. Require reviewed changes for policy, schema, approval logic and model egress. Document rollback and migration compatibility.

## Commercial roadmap
Community: local single organization, imports, evidence, reports. Professional: advanced review templates and optional BYOK. Team: multiple engagements, roles, approvals, retest collaboration. Enterprise: private deployment, SSO, retention controls, audit exports, customer model gateway, governance. Validate demand with a few consenting pilot users, compare time saved, accuracy and workflow fit. Review licenses, privacy terms, support commitments, abuse prevention, contractual restrictions and data residency before offering service. No guaranteed complete vulnerability detection or autonomous compromise marketing.

## Release evidence
Each release records git commit, schema version, dependencies/model digest, test results, benchmark dataset version, known limitations, security review, backup/restore test and release approver. Maintain changelog and issue tracker. Do not mark unimplemented features as complete. Beta users must understand limitations and analyst responsibility.
