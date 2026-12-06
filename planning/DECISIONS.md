# MVP scope and decision log

## Accepted MVP scope

The v4.0 blueprint approved for implementation defines PN Sentinel as a local-first workspace for authorized network assessment review. Start with a single private deployment and a deterministic walkthrough using synthetic evidence. An engagement lead approves a versioned scope with written authorization, exclusions and an expiry. An analyst imports evidence, reviews the normalized asset and service inventory, and evaluates candidate findings and coverage. An authorized reviewer approves supported findings and the report. The first reporting path produces a reviewed Markdown snapshot. Retest records preserve the original finding and report history.

The application accepts approved artifacts from independently operated tools and confines workers to registered import, review and reporting jobs. The scope policy denies target-network access, target-facing actions and arbitrary commands. Evidence originals remain immutable while retained, and confirmed findings require traceable evidence and human approval. Coverage records missing or inconclusive evidence separately from assessed outcomes. The model can draft recommendations within the same evidence and policy boundaries. Core review and reporting must work with rule-only processing, cloud disabled and a zero cloud budget. Development and CI use synthetic fixtures and mock providers.

G0–G7 must pass for the MVP. The v4.0 readiness sequence requires H-01–H-15, P-01–P-14 and Q-01–Q-12 before any P-15 pilot or P-16 production acceptance. Advanced import families, external integrations, hosted model processing and enterprise deployment follow their own backlog tasks and gates.

The [product definition](../design/docs/01-product.md), [policy](../design/docs/03-policy-threat-model.md), [build order](../design/planning/BUILD-ORDER.md) and [v4.0 implementation contracts](../design/docs/16-implementation-contracts.md) provide the source requirements.

## Architecture decisions

| ADR | Status | Decision | Open qualification |
|---|---|---|---|
| ADR-001 | Accepted for development | Use PN Sentinel by PentestNotes as the working name. | Verify brand, domain and trademark before public use. |
| ADR-002 | Accepted | Keep the core local-first. Use mock providers initially and retain rule-only operation when models are unavailable. | Qualify a local model and runtime on measured hardware before enabling assistance. |
| ADR-003 | Accepted | Deliver the network evidence review workflow first. | Verify real import formats and versions before claiming compatibility. |
| ADR-004 | Accepted | Use the blueprint stack of FastAPI, Next.js/TypeScript and PostgreSQL in a modular monolith with an isolated parser worker. | Pin and verify dependency versions and licenses in the tooling tasks. |
| ADR-005 | Accepted | Use PostgreSQL as the authoritative task store with a transactional outbox. | Measure throughput before adding a separate broker. |
| ADR-006 | Accepted as architecture direction | Use LangGraph for bounded review orchestration with durable checkpoints. | Verify the library API and recovery behavior in M5. |
| ADR-007 | Accepted | Use PostgreSQL for relationships and pgvector for the retrieval phase. | Measure retrieval and storage needs on the selected hardware. |
| ADR-008 | Accepted | Use Markdown as the baseline report and evaluate SysReptor for approved draft export. | Verify the deployed version, API, license, template and destination before enabling the integration. |
| ADR-009 | Accepted | Limit PN Sentinel to imported evidence and analyst-led review. Policy and human approvals govern all permitted actions. | Verify isolation, authorization, stop and revocation through the applicable gates. |
| ADR-010 | Accepted | Use synthetic data in development and CI. | Client data requires explicit authorization, retention and confidentiality controls, and readiness gates. |
| ADR-011 | Accepted | Keep deployment private. | Confirm the deployment host, private ingress, backup destination and recovery procedures. |
| ADR-012 | Accepted as architecture direction | Use OIDC for authentication. | Select and verify an identity provider before M1 authentication work. |
| ADR-013 | Accepted | The engagement's assigned lead approves an immutable scope revision, including a revision they drafted. Approving a revision revokes any earlier approval for that engagement. Approval records the approver and time. Revocation and expiry deny new work. | Follows `design/docs/03-policy-threat-model.md` ("Require lead approval of immutable revision"). A separate reviewer remains required for sensitive exports. Revisit when the organization has more than one lead. |
| ADR-014 | Accepted | A requester can never decide their own action approval. A reviewer of the same organization decides, with a reason (leads were removed after review finding R1: they could decide approvals for engagements they cannot see). Approvals are one-time, expire within 7 days and never outlive the scope. | Implements the design's "separate reviewer for sensitive exports". An organization with one person cannot export until it adds a reviewer. This is intentional. |
| ADR-015 | Accepted by owner (risk acknowledged) | The GitHub repository stays public. The owner directed continued implementation without waiting for gate reviews. | The design assumes a private repository. Consequences: never commit client data, scan output, credentials or real hostnames; use synthetic fixtures only; keep secret scanning in CI. Revisit before any client data enters the system. Gate evidence is still recorded and independent review remains pending. |
| ADR-016 | Accepted (owner directed continuous progress) | G4 software criteria are evidenced, but the real-model benchmark (M4-03/M4-04) needs the owner's hardware. M5 orchestration work proceeds meanwhile because it does not depend on model quality; G4 remains open and AI features may not be used in any pilot until the benchmark is measured. | Avoids idling on an owner-hardware dependency without weakening the release gate. |
| ADR-017 | Accepted (implements ADR-006) | The coordinator uses LangGraph 1.2.25 with langgraph-checkpoint-postgres 3.2.1, pinned. Checkpoint tables are created by migration 0040 in schema `sentinel_graph` (LangGraph's own layout, migrations 0-9 recorded as applied); the application never calls `setup()` or needs DDL. Threads are `<org>:<run>` and forced row security limits each tenant to its own threads. State is validated as references only. LangGraph pulls in `langsmith`; the coordinator refuses to start if LangSmith/LangChain tracing is enabled, so no trace leaves the host. | Upgrading either library requires checking its checkpoint migrations against 0040 and re-running the crash/resume test. pip-audit: no known vulnerabilities (2026-12-02). |

## Owner instructions

- **2026-12-04, owner: "U just complete the tings".** Taken as approval to keep M8-01, M7-06 and M7-07 and to continue past owner-blocked tasks (M7-04/05) with work that can be built and verified locally with synthetic data and mock providers. Not covered, and still needing the owner:
  - real host deployment, real identity provider and TLS;
  - paid services and client data;
  - license, backup-destination and key-custody choices;
  - GPU and SysReptor.

  Security constraints and independent review still apply to every task.

- **2026-12-04, owner decisions:**
  1. Deployment domain `ai.pentestnotes.tech`, on the owner's home server. Per design/docs/10 it stays on private ingress (VPN only) until the independent security review; public exposure is a separate owner decision after that review.
  2. S-1: move the images to Python 3.13 ("fix it").
  3. S-2: gosu CVEs in the pgvector image accepted ("Ok"); the binary is never executed. Recheck each release.
  4. S-3: the human security review happens once the whole app is ready. It still blocks any client data and the pilot.
  5. The home server hosts the deployment. Backups must also go to a second location off that server (open: which one), and the offline key holder is open.

- **2026-12-04, owner:** install on the owner's PC (DEVIL) at the end, once every task that can be built here is complete. Until then: build and verify everything locally. Tasks that need the real machine wait for that install: M7-04/05, real-hardware benchmarks (H-10 and M4), and the pilot items.

## Data rules

- **2026-12-04 (M7-09):** engagement content (evidence, findings, reports) is never ingested into the knowledge base or its embeddings. That store is organization reference material outside engagement retention; see docs/operations/retention.md.

## Unresolved decisions

| Decision | Needed for |
|---|---|
| Confirm the physical deployment and model hosts. Measure their CPU, memory, disk, OS and idle free resources. Confirm Docker support, power reliability and backup destination. | Staging and hardware-dependent benchmarks. M0-02 uses the measured Codex Cloud workspace. |
| Confirm the private Git repository and branch rules. | M0-03 |
| Select OIDC provider, dependency versions and licenses, private artifact storage configuration and local model candidates. | Workspace, authentication, evidence and model milestones |
| Identify the actual ScanRunner repository and versioned export samples. Confirm the SysReptor deployment, API/authentication, report design and license. | Import and reporting integration tasks |
| Agree on engagement authorization, export approvers, data classification, retention and legal holds, and provider policy. | Policy implementation and any client use |
| Select approved evaluation data and establish performance baselines. | Hardening and pilot readiness |
| Resolve production hosting, product name, distribution license, commercial model and support obligations. | Pilot or production decisions where applicable |
| 2026-12-06: OWASP ZAP import. ZAP reports name sites by host name only, while assets are IP addresses matched to scope by address. Supporting ZAP needs host-name assets and host-name scope matching, a data-model and scope-policy change. Burp Suite exports carry the IP and are supported. | M8-02 (ZAP part) |
| 2026-12-06: Email notifications. Only an in-app inbox is built; email would send engagement data to an outside mail service and needs an SMTP account and the owner's approval. | Notifications by email |

## Risks

| Risk | Mitigation |
|---|---|
| Local model too slow or weak | Benchmark and retain rule-only review. |
| Scope creep | Use milestone gates and prioritize the synthetic import-to-report workflow. |
| False positives or missed findings | Use labeled fixtures, evidence-backed review and documented limitations. |
| Server outage | Verify power protection, durable checkpoints and backup restore. |
| Confidentiality loss | Enforce tenant isolation, redaction, offline defaults and explicit egress policy. |
| Integration mismatch | Verify versions and use adapter fixtures and fallbacks. |
| Untrusted artifacts or model output | Isolate parsers, validate structured outputs and enforce deterministic policy. |
| Unverified cost estimates | Measure hardware usage and approved provider costs before committing to purchases. |
