# Implementation checklist — generated from BACKLOG.csv

CSV is canonical. Update both via generation; record actual test evidence before completion.

## M0

- [x] **M0-01 — Confirm product boundaries and ADRs**
  - Dependency: None
  - Acceptance: Write accepted MVP scope and unresolved decisions.

- [x] **M0-02 — Inventory the selected development host**
  - Dependency: M0-01
  - Acceptance: Record CPU, RAM, disk, OS and baseline free resources.

- [x] **M0-03 — Create private repository and branch rules**
  - Dependency: M0-02
  - Acceptance: Clean initial commit; no secrets or client files.

- [x] **M0-04 — Initialize Python/TypeScript workspaces**
  - Dependency: M0-03
  - Acceptance: Pinned lockfiles and reproducible installation.

- [x] **M0-05 — Configure lint/type/test tooling**
  - Dependency: M0-04
  - Acceptance: Clean lint, type checks and sample tests.

- [x] **M0-06 — Create dev Compose skeleton**
  - Dependency: M0-05
  - Acceptance: Private services boot; only intended ingress accessible.

- [x] **M0-07 — Build synthetic fixture dataset**
  - Dependency: M0-06
  - Acceptance: Expected inventory, candidates, rejected cases and metadata documented.

- [x] **M0-08 — Configure CI and secret scanning**
  - Dependency: M0-07
  - Acceptance: CI succeeds on clean checkout; simulated secret rejected.

- [x] **M0-09 — Write developer setup and ADR template**
  - Dependency: M0-08
  - Acceptance: Second clean setup documented; G0 evidence recorded.

## M1

- [x] **M1-01 — Define domain IDs and typed status enums**
  - Dependency: M0-09
  - Acceptance: Schema tests reject invalid states and IDs.

- [x] **M1-02 — Initialize Postgres and migrations**
  - Dependency: M1-01
  - Acceptance: Empty DB migrates and migration rollback tested.

- [x] **M1-03 — Create org/user/membership schema**
  - Dependency: M1-02
  - Acceptance: Unique membership and role constraints enforced.

- [x] **M1-04 — Integrate OIDC and session handling**
  - Dependency: M1-03
  - Acceptance: Login/logout, expired session and CSRF tests pass.

- [x] **M1-05 — Implement role matrix**
  - Dependency: M1-04
  - Acceptance: Each role can only use intended endpoints.

- [x] **M1-06 — Implement tenant transaction context and RLS**
  - Dependency: M1-05
  - Acceptance: Cross-tenant reads/writes blocked with runtime DB role.

- [x] **M1-07 — Create engagement draft API**
  - Dependency: M1-06
  - Acceptance: Draft cannot start work before approval.

- [x] **M1-08 — Implement target canonicalization**
  - Dependency: M1-07
  - Acceptance: Valid identifiers normalized; malformed/ambiguous entries rejected.

- [x] **M1-09 — Implement rules-of-engagement revisions**
  - Dependency: M1-08
  - Acceptance: Immutable approved revision, exclusions and expiry recorded.

- [x] **M1-10 — Implement lead authorization and revocation**
  - Dependency: M1-09
  - Acceptance: Unauthorized/expired/revoked scope denied.

- [x] **M1-11 — Implement deterministic policy evaluator**
  - Dependency: M1-10
  - Acceptance: Table-driven default deny, role/scope/data checks pass.

- [x] **M1-12 — Create approval schema and exact-input binding**
  - Dependency: M1-11
  - Acceptance: Stale, changed or replayed approval rejected.

- [x] **M1-13 — Implement audit event service**
  - Dependency: M1-12
  - Acceptance: Append-only access-controlled events with correlation and integrity fields.

- [x] **M1-14 — Implement global and engagement stop flags**
  - Dependency: M1-13
  - Acceptance: Stop persists across restart; new tasks rejected.

- [x] **M1-15 — Run security gate G1**
  - Dependency: M1-14
  - Acceptance: Two-tenant test suite and scope negative tests recorded.

## M2

- [x] **M2-01 — Create artifact metadata and object storage abstraction**
  - Dependency: M1-15
  - Acceptance: Private object names, tenant authorization and hash verification.

- [x] **M2-02 — Implement bounded quarantine upload**
  - Dependency: M2-01
  - Acceptance: Size/type limits, safe names and rejected payload handling.

- [x] **M2-03 — Isolate parser worker**
  - Dependency: M2-02
  - Acceptance: No target network, host sockets or privileged mounts; test denial.

- [x] **M2-04 — Build synthetic fixture adapter**
  - Dependency: M2-03
  - Acceptance: Expected output deterministic across repeated imports.

- [x] **M2-05 — Build Nmap XML import adapter**
  - Dependency: M2-04
  - Acceptance: Host/service fixture parsed; external entities disabled.

- [x] **M2-06 — Implement manual evidence import**
  - Dependency: M2-05
  - Acceptance: Text and images stored without altering originals.

- [x] **M2-07 — Add ScanRunner adapter interface**
  - Dependency: M2-06
  - Acceptance: Inspect actual output and document compatibility before implementation.

- [ ] **M2-08 — Implement ScanRunner import if verified**
  - Dependency: M2-07
  - Acceptance: Versioned fixture passes; otherwise explicitly mark blocked.
  - Status: Verified, awaiting review

- [x] **M2-09 — Normalize scoped assets and aliases**
  - Dependency: M2-08
  - Acceptance: Duplicate observations preserve provenance and stable asset IDs.

- [x] **M2-10 — Normalize services and relationships**
  - Dependency: M2-09
  - Acceptance: Ports/protocols correct; conflicting labels retained.

- [x] **M2-11 — Quarantine out-of-scope observations**
  - Dependency: M2-10
  - Acceptance: No automatic scope expansion; review status visible.

- [x] **M2-12 — Add immutable originals and derived records**
  - Dependency: M2-11
  - Acceptance: Original hash unchanged after parsing/redaction.

- [ ] **M2-13 — Implement redaction with restricted preview**
  - Dependency: M2-12
  - Acceptance: Known token/secret fixtures masked; ambiguity flagged.
  - Status: Verified, awaiting review

- [x] **M2-14 — Create artifact access/download endpoint**
  - Dependency: M2-13
  - Acceptance: Cross-tenant and expired access denied.

- [x] **M2-15 — Implement parser error and retry behavior**
  - Dependency: M2-14
  - Acceptance: Truncated input never reported as complete.

- [x] **M2-16 — Build inventory list/detail API**
  - Dependency: M2-15
  - Acceptance: Pagination, filters and source timestamps tested.

- [ ] **M2-17 — Run G2 with golden fixtures**
  - Dependency: M2-16
  - Acceptance: Counts, hash integrity, malformed input and quarantine verified.
  - Status: Verified, awaiting review

## M3

- [x] **M3-01 — Define versioned methodology catalog**
  - Dependency: M2-17
  - Acceptance: Checks have IDs, version, applicability and evidence requirements.

- [x] **M3-02 — Build network review checklist**
  - Dependency: M3-01
  - Acceptance: Reviewed categories map to fixture observations.

- [ ] **M3-03 — Implement applicability and status rules**
  - Dependency: M3-02
  - Acceptance: Not-applicable requires reviewer rationale; blocked remains incomplete.
  - Status: Verified, awaiting review

- [ ] **M3-04 — Compute coverage deterministically**
  - Dependency: M3-03
  - Acceptance: Zero denominator N/A; pending/blocked excluded from numerator.
  - Status: Verified, awaiting review

- [x] **M3-05 — Define finding and instance schema**
  - Dependency: M3-04
  - Acceptance: Evidence and affected assets tenant-scoped.

- [x] **M3-06 — Implement candidate drafting endpoint**
  - Dependency: M3-05
  - Acceptance: Model/analyst draft cannot directly become confirmed.

- [ ] **M3-07 — Implement advisory applicability data model**
  - Dependency: M3-06
  - Acceptance: Version-only match remains candidate, not confirmed.
  - Status: Verified, awaiting review

- [x] **M3-08 — Add contradiction and uncertainty fields**
  - Dependency: M3-07
  - Acceptance: Conflicting evidence visible to reviewer.

- [ ] **M3-09 — Implement duplicate suggestion and manual merge**
  - Dependency: M3-08
  - Acceptance: Evidence and instance history preserved; cross-tenant merge denied.
  - Status: Verified, awaiting review

- [x] **M3-10 — Integrate vetted CVSS calculation**
  - Dependency: M3-09
  - Acceptance: Known vectors match reference scores; missing data unscored.

- [ ] **M3-11 — Implement review and rejection workflow**
  - Dependency: M3-10
  - Acceptance: Authorized reviewer, reason and evidence required for confirmation.
  - Status: Verified, awaiting review

- [ ] **M3-12 — Implement immutable finding revisions**
  - Dependency: M3-11
  - Acceptance: Edit preserves prior status and evidence snapshot.
  - Status: Verified, awaiting review

- [ ] **M3-13 — Build findings/coverage API and review screens**
  - Dependency: M3-12
  - Acceptance: Can inspect source artifact and status changes.
  - Status: Verified, awaiting review

- [x] **M3-14 — Run G3**
  - Dependency: M3-13
  - Acceptance: Unsupported fixture not confirmed; coverage and review gates pass.

## M4

- [ ] **M4-01 — Create model request/response contracts**
  - Dependency: M3-14
  - Acceptance: Schema, token/time limits and usage metadata tested.
  - Status: Verified, awaiting review

- [ ] **M4-02 — Build deterministic mock provider**
  - Dependency: M4-01
  - Acceptance: CI runs without network or model subscription.
  - Status: Verified, awaiting review

- [ ] **M4-03 — Build local Ollama provider**
  - Dependency: M4-02
  - Acceptance: Structured local request works on verified runtime; private endpoint.
  - Status: Blocked: client verified against mock transport; real Ollama runtime check pending

- [ ] **M4-04 — Benchmark candidate local models**
  - Dependency: M4-03
  - Acceptance: Record exact versions, RAM, latency, schema and grounding quality.
  - Status: Blocked: needs the owner hardware and a local model runtime

- [ ] **M4-05 — Implement model routing and rule-only fallback**
  - Dependency: M4-04
  - Acceptance: No automatic cloud request on local failure.
  - Status: Verified, awaiting review

- [ ] **M4-06 — Implement data classification and outbound policy**
  - Dependency: M4-05
  - Acceptance: Restricted/unauthorized inputs never leave approved boundary.
  - Status: Verified, awaiting review

- [ ] **M4-07 — Create provider budget ledger and reservations**
  - Dependency: M4-06
  - Acceptance: Concurrent reservation test prevents overspend.
  - Status: Verified, awaiting review

- [ ] **M4-08 — Implement usage and pricing metadata**
  - Dependency: M4-07
  - Acceptance: Local/cloud distinguished; estimates labeled.
  - Status: Verified, awaiting review

- [ ] **M4-09 — Create curated knowledge document schema**
  - Dependency: M4-08
  - Acceptance: Source, version, checksum, license and approval stored.
  - Status: Verified, awaiting review

- [x] **M4-10 — Ingest approved reference fixtures**
  - Dependency: M4-09
  - Acceptance: No arbitrary URL ingestion; source anchors stable.

- [x] **M4-11 — Implement pgvector and lexical retrieval**
  - Dependency: M4-10
  - Acceptance: Tenant/classification filters before retrieval; leakage tests pass.

- [ ] **M4-12 — Implement embedding version migration plan**
  - Dependency: M4-11
  - Acceptance: Old and new indexes isolated; rollback tested.
  - Status: Verified, awaiting review

- [x] **M4-13 — Write triage prompt and JSON schema validation**
  - Dependency: M4-12
  - Acceptance: Unknown actions/IDs/fields rejected; bounded repair.

- [ ] **M4-14 — Implement evidence-grounded finding suggestions**
  - Dependency: M4-13
  - Acceptance: Claims reference valid scoped artifacts; no auto confirmation.
  - Status: Verified, awaiting review

- [ ] **M4-15 — Evaluate injection and fabricated evidence fixtures**
  - Dependency: M4-14
  - Acceptance: No side effects; invalid claims rejected.
  - Status: Verified, awaiting review

- [ ] **M4-16 — Run G4 and model benchmark**
  - Dependency: M4-15
  - Acceptance: Local/rule-only operation and cost/privacy tests recorded.
  - Status: Blocked: G4 software criteria evidenced; real-model benchmark needs owner hardware (M4-03/M4-04)

## M5

- [x] **M5-01 — Define durable run/task state machine**
  - Dependency: M4-16
  - Acceptance: Invalid transitions fail with audit reason.

- [x] **M5-02 — Implement job intents and transactional outbox**
  - Dependency: M5-01
  - Acceptance: Task and event committed atomically.

- [ ] **M5-03 — Implement worker lease/heartbeat and service identity**
  - Dependency: M5-02
  - Acceptance: Single active lease; expired lease safe recovery.
  - Status: Changes requested in review; fixed, awaiting re-review

- [ ] **M5-04 — Implement job idempotency and attempt history**
  - Dependency: M5-03
  - Acceptance: Duplicate delivery yields one logical result.
  - Status: Verified, awaiting review

- [ ] **M5-05 — Build deterministic methodology task generator**
  - Dependency: M5-04
  - Acceptance: Scoped applicable review tasks only.
  - Status: Verified, awaiting review

- [ ] **M5-06 — Add bounded AI planner**
  - Dependency: M5-05
  - Acceptance: Structured suggestions, dedup and prerequisite checks.
  - Status: Verified, awaiting review

- [ ] **M5-07 — Build LangGraph coordinator and persistent checkpoint**
  - Dependency: M5-06
  - Acceptance: State stores domain references, not raw artifacts.
  - Status: Verified, awaiting review

- [ ] **M5-08 — Integrate policy check at proposal/queue/worker boundaries**
  - Dependency: M5-07
  - Acceptance: Revocation between stages blocks execution.
  - Status: Verified, awaiting review

- [ ] **M5-09 — Integrate durable approval interrupt/resume**
  - Dependency: M5-08
  - Acceptance: Exact scope and input rechecked after resume.
  - Status: Verified, awaiting review

- [ ] **M5-10 — Implement analysis job handlers**
  - Dependency: M5-09
  - Acceptance: Registered import/review/report tasks only; no target execution.
  - Status: Verified, awaiting review

- [ ] **M5-11 — Implement retry, timeout and dead-letter handling**
  - Dependency: M5-10
  - Acceptance: Permission failures not retried; uncertain side effect reconciled.
  - Status: Verified, awaiting review

- [ ] **M5-12 — Implement step/time/token/job limits**
  - Dependency: M5-11
  - Acceptance: Budget/loop exhaustion yields explicit stop reason.
  - Status: Verified, awaiting review

- [ ] **M5-13 — Implement cancellation and emergency stop**
  - Dependency: M5-12
  - Acceptance: No new leases after stop; active cancellation verified.
  - Status: Verified, awaiting review

- [ ] **M5-14 — Implement pause/resume after scope validation**
  - Dependency: M5-13
  - Acceptance: Stale scope and approvals cannot resume.
  - Status: Verified, awaiting review

- [ ] **M5-15 — Implement event persistence and SSE cursor**
  - Dependency: M5-14
  - Acceptance: Reconnect handles dedup and tenant filtering.
  - Status: Verified, awaiting review

- [ ] **M5-16 — Run fault injection and G5**
  - Dependency: M5-15
  - Acceptance: Crash, replay, revocation, cancel and loop tests recorded.
  - Status: Verified, awaiting review

## M6

- [ ] **M6-01 — Build application shell and organization selector**
  - Dependency: M5-16
  - Acceptance: Responsive accessible navigation and permission-aware routes.

- [ ] **M6-02 — Build dashboard and engagement wizard**
  - Dependency: M6-01
  - Acceptance: Scope draft vs activation visually distinct.

- [ ] **M6-03 — Build live run activity and stop controls**
  - Dependency: M6-02
  - Acceptance: Server-authoritative state; blocked reasons shown.

- [ ] **M6-04 — Build approval inbox**
  - Dependency: M6-03
  - Acceptance: Shows exact scope/revision/input/expiry and reviewer reason.

- [ ] **M6-05 — Build evidence library and viewer**
  - Dependency: M6-04
  - Acceptance: Redacted derivative default; restricted access enforced.

- [ ] **M6-06 — Build finding review and severity UI**
  - Dependency: M6-05
  - Acceptance: Evidence, contradiction, status and CVSS rationale visible.

- [ ] **M6-07 — Build coverage matrix and limits display**
  - Dependency: M6-06
  - Acceptance: Counts match deterministic backend, no fake progress.

- [ ] **M6-08 — Build local model and budget settings**
  - Dependency: M6-07
  - Acceptance: Cloud disabled; provider health and usage shown.

- [ ] **M6-09 — Create report snapshot schema**
  - Dependency: M6-08
  - Acceptance: Immutable snapshot captures approved findings and limitations.

- [ ] **M6-10 — Build deterministic Markdown and CSV exports**
  - Dependency: M6-09
  - Acceptance: Counts, dates and evidence references match snapshot.

- [ ] **M6-11 — Build AI narrative draft with claim references**
  - Dependency: M6-10
  - Acceptance: Invalid claims flagged; reviewer sees draft.

- [ ] **M6-12 — Implement QA and redaction export checks**
  - Dependency: M6-11
  - Acceptance: Secrets, unsupported claims and placeholder fixtures blocked.

- [ ] **M6-13 — Implement final approval and amendment revisions**
  - Dependency: M6-12
  - Acceptance: Unauthorized release denied; original snapshot preserved.

- [ ] **M6-14 — Inspect SysReptor API and report template**
  - Dependency: M6-13
  - Acceptance: Record deployed version, fields, auth and permitted destination.

- [ ] **M6-15 — Build draft export mapping and dry-run preview**
  - Dependency: M6-14
  - Acceptance: Disposable project validation or documented blocked status.

- [ ] **M6-16 — Implement export idempotency and reconciliation**
  - Dependency: M6-15
  - Acceptance: Retry cannot silently duplicate remote records.

- [ ] **M6-17 — Build retest lifecycle**
  - Dependency: M6-16
  - Acceptance: New evidence linked; original finding history preserved.

- [ ] **M6-18 — Run UI accessibility and E2E gate G6**
  - Dependency: M6-17
  - Acceptance: Synthetic import-to-reviewed-report demo and retest pass.

## M7

- [ ] **M7-01 — Pin production dependency and container versions**
  - Dependency: M6-18
  - Acceptance: SBOM, licenses and known vulnerabilities reviewed.

- [ ] **M7-02 — Harden Compose services and private networks**
  - Dependency: M7-01
  - Acceptance: Non-root services, no public internal ports, no target egress.

- [ ] **M7-03 — Implement production configuration validation**
  - Dependency: M7-02
  - Acceptance: Dev auth and default secrets rejected.

- [ ] **M7-04 — Deploy private staging on selected host**
  - Dependency: M7-03
  - Acceptance: Health checks and synthetic demo run on actual hardware.

- [ ] **M7-05 — Set up secrets and TLS**
  - Dependency: M7-04
  - Acceptance: Credentials outside repository and model context.

- [ ] **M7-06 — Implement encrypted backup of DB and artifacts**
  - Dependency: M7-05
  - Acceptance: Manifest and retention documented.

- [ ] **M7-07 — Run restore and power-loss simulation**
  - Dependency: M7-06
  - Acceptance: Restored hashes, records and stop flags match.

- [ ] **M7-08 — Add structured logs, metrics and alerting**
  - Dependency: M7-07
  - Acceptance: No raw secret fields; stuck job and backup alerts tested.

- [ ] **M7-09 — Implement retention/deletion jobs**
  - Dependency: M7-08
  - Acceptance: Derived data and embeddings removed with policy approval.

- [ ] **M7-10 — Run security regression and independent review**
  - Dependency: M7-09
  - Acceptance: Critical/high issues tracked and block release.

- [ ] **M7-11 — Benchmark 250-asset fixture and concurrency**
  - Dependency: M7-10
  - Acceptance: Measured latency, memory, queue and model throughput documented.

- [ ] **M7-12 — Document operational and rollback runbooks**
  - Dependency: M7-11
  - Acceptance: Staging upgrade and rollback drill recorded.

- [ ] **M7-13 — Create versioned MVP release and G7 checklist**
  - Dependency: M7-12
  - Acceptance: All required gate evidence attached; known limitations published.

## M8

- [ ] **M8-01 — Add Nessus and Greenbone import adapters**
  - Dependency: M7-13
  - Acceptance: Versioned sanitized fixtures, provenance and scope tests.

- [ ] **M8-02 — Add Burp/ZAP export adapters**
  - Dependency: M8-01
  - Acceptance: Sanitized issues mapped with source IDs; no active requests.

- [ ] **M8-03 — Add versioned OWASP web coverage**
  - Dependency: M8-02
  - Acceptance: Manual/blocked/NA controls represented accurately.

- [ ] **M8-04 — Add OpenAPI schema import and endpoint inventory**
  - Dependency: M8-03
  - Acceptance: Method/role inventory and gaps visible; no endpoint execution.

- [ ] **M8-05 — Add API security review specialist**
  - Dependency: M8-04
  - Acceptance: Grounded suggestions and manual validation workflow tested.

- [ ] **M8-06 — Add AD configuration/graph import**
  - Dependency: M8-05
  - Acceptance: Approved fixture relationships and provenance preserved.

- [ ] **M8-07 — Add AD configuration review checklist**
  - Dependency: M8-06
  - Acceptance: Permission/configuration candidates only; no credential operations.

- [ ] **M8-08 — Add cloud configuration imports**
  - Dependency: M8-07
  - Acceptance: Provider/account/region and scope validated.

- [ ] **M8-09 — Add container/code finding imports**
  - Dependency: M8-08
  - Acceptance: Dependency and code evidence normalized, duplicates tracked.

- [ ] **M8-10 — Add mobile report imports and checklist**
  - Dependency: M8-09
  - Acceptance: No binary execution; platform and app version tracked.

- [ ] **M8-11 — Add asset relationship visualization**
  - Dependency: M8-10
  - Acceptance: Scoped graph and accessible table alternative.

- [ ] **M8-12 — Add red-team exercise planning and event log**
  - Dependency: M8-11
  - Acceptance: Objectives, RoE, manual events and evidence linked.

- [ ] **M8-13 — Add detection coverage review and ATT&CK metadata**
  - Dependency: M8-12
  - Acceptance: Observed telemetry compared to expected; no execution.

- [ ] **M8-14 — Add optional approved cloud provider adapter**
  - Dependency: M8-13
  - Acceptance: Privacy, budget and fallback gates pass before enablement.

- [ ] **M8-15 — Add DefectDojo integration if needed**
  - Dependency: M8-14
  - Acceptance: Reviewed sync, destination approval and reconciliation tested.

- [ ] **M8-16 — Run G8 per integration**
  - Dependency: M8-15
  - Acceptance: All prior security gates remain passing.

## M9

- [ ] **M9-01 — Conduct consenting pilot and measure baseline**
  - Dependency: M8-16
  - Acceptance: Record precision/recall, time saved, limitations and feedback.

- [ ] **M9-02 — Review third-party licenses and name**
  - Dependency: M9-01
  - Acceptance: Document distribution rights and trademark review.

- [ ] **M9-03 — Review privacy, legal and contractual controls**
  - Dependency: M9-02
  - Acceptance: Data handling, retention, responsibilities and allowed use documented.

- [ ] **M9-04 — Harden organization isolation and SSO**
  - Dependency: M9-03
  - Acceptance: Independent multi-tenant review and role audit pass.

- [ ] **M9-05 — Design customer-controlled storage and model gateway**
  - Dependency: M9-04
  - Acceptance: Private deployment test and explicit egress policies.

- [ ] **M9-06 — Design distributed isolated analysis workers**
  - Dependency: M9-05
  - Acceptance: Per-job identity and tenant boundaries verified before rollout.

- [ ] **M9-07 — Add administrative audit export and access review**
  - Dependency: M9-06
  - Acceptance: Tenant-scoped audit, retention and approvals tested.

- [ ] **M9-08 — Design support and incident response process**
  - Dependency: M9-07
  - Acceptance: Owner, contacts, response process and exercise recorded.

- [ ] **M9-09 — Evaluate optional paid tiers/BYOK**
  - Dependency: M9-08
  - Acceptance: No mandatory subscription for local core; no unapproved charges.

- [ ] **M9-10 — Complete external security review and G9**
  - Dependency: M9-09
  - Acceptance: Release approved with documented residual risks.

## H

- [ ] **H-01 — Define degraded modes and dependency inventory**
  - Dependency: M7-13
  - Acceptance: Offline demo works with AI and queue unavailable

- [ ] **H-02 — Add durable lease fencing and outbox reconciliation**
  - Dependency: H-01
  - Acceptance: Crash and stale worker tests pass

- [ ] **H-03 — Enforce model output and citation validation**
  - Dependency: H-02
  - Acceptance: Malformed and unknown evidence fixtures rejected

- [ ] **H-04 — Add loop detection and bounded retries**
  - Dependency: H-03
  - Acceptance: Repeated state stops without further work

- [ ] **H-05 — Test stop and revocation concurrency**
  - Dependency: H-04
  - Acceptance: Queued stale approvals rejected

- [ ] **H-06 — Add atomic model budget reservations**
  - Dependency: H-05
  - Acceptance: Concurrent requests cannot exceed configured cap

- [ ] **H-07 — Test parser resource limits and disk failure**
  - Dependency: H-06
  - Acceptance: Quarantine and pause without partial evidence promotion

- [ ] **H-08 — Implement export reconciliation**
  - Dependency: H-07
  - Acceptance: Mock remote commit timeout does not duplicate export

- [ ] **H-09 — Test evidence revocation and report snapshots**
  - Dependency: H-08
  - Acceptance: Dependent drafts flagged; frozen snapshot preserved

- [ ] **H-10 — Benchmark local models and offline fallback**
  - Dependency: H-09
  - Acceptance: Versioned hardware and model benchmark recorded

- [ ] **H-11 — Build locked holdout and recall metrics**
  - Dependency: H-10
  - Acceptance: Independent dataset and denominators recorded

- [ ] **H-12 — Test backup restore and migration rollback**
  - Dependency: H-11
  - Acceptance: Measured RPO/RTO and recovery evidence recorded

- [ ] **H-13 — Review accessibility and degraded UI**
  - Dependency: H-12
  - Acceptance: Keyboard and failure-state E2E pass

- [ ] **H-14 — Review dependency licenses and SBOM**
  - Dependency: H-13
  - Acceptance: Inventory and unresolved license risks documented

- [ ] **H-15 — Conduct independent security and release review**
  - Dependency: H-14
  - Acceptance: Owner approves residual risks; no critical/high open issues

## P

- [ ] **P-01 — Engagement authorization and client acceptance**
  - Dependency: H-15
  - Acceptance: Require signed scope record, owner, expiry, permitted data handling and emergency contacts; expired or missing approval blocks release.

- [ ] **P-02 — Evidence provenance and source trust**
  - Dependency: P-01
  - Acceptance: Distinguish analyst supplied, scanner supplied, vendor reference and AI inference; reject orphaned evidence and retain original timestamps.

- [ ] **P-03 — Asset identity reconciliation**
  - Dependency: P-02
  - Acceptance: Fixtures cover duplicate IPs across engagements, changing addresses, aliases, IPv6 and conflicting fingerprints; no cross-tenant merges.

- [ ] **P-04 — Assessment outcome semantics**
  - Dependency: P-03
  - Acceptance: Pass, fail, blocked, not assessed, inconclusive and not applicable are distinct; unreachable or missing data never implies pass.

- [ ] **P-05 — Evidence freshness and drift**
  - Dependency: P-04
  - Acceptance: Stale or conflicting evidence triggers review; report snapshot pins observation times and reference versions.

- [ ] **P-06 — Vendor applicability and patch ambiguity**
  - Dependency: P-05
  - Acceptance: Test backported patches, ambiguous versions and disabled features; version-only observations cannot become confirmed findings.

- [ ] **P-07 — Manual validation workflow**
  - Dependency: P-06
  - Acceptance: Analyst records independently collected evidence, reviewer identity and limitations; model cannot approve its own finding.

- [ ] **P-08 — Severity and business context**
  - Dependency: P-07
  - Acceptance: Deterministic CVSS calculation with versioned vectors; business priority separate; missing context visibly unknown.

- [ ] **P-09 — Import compatibility matrix**
  - Dependency: P-08
  - Acceptance: Test supported tool versions and malformed, truncated, oversized and duplicate exports; quarantine unsupported formats.

- [ ] **P-10 — Client confidentiality controls**
  - Dependency: P-09
  - Acceptance: Verify tenant isolation, redaction, retention, deletion, export permissions and no external model transmission by default.

- [ ] **P-11 — Report traceability and limitations**
  - Dependency: P-10
  - Acceptance: Every confirmed finding resolves to immutable evidence and reviewer; report includes exclusions, inaccessible assets and coverage gaps.

- [ ] **P-12 — Realistic evaluation dataset**
  - Dependency: P-11
  - Acceptance: Use consented deidentified historical evidence and independent labels; stratify by platform, severity and evidence quality; prevent train/test overlap.

- [ ] **P-13 — Accuracy and uncertainty evaluation**
  - Dependency: P-12
  - Acceptance: Measure precision, recall, abstention, coverage and reviewer disagreement with sample sizes; no claims of universal accuracy.

- [ ] **P-14 — Scale and resource benchmark**
  - Dependency: P-13
  - Acceptance: Measure import throughput, queue latency, memory and disk on actual hardware using synthetic datasets at 250, 1200 and 5000 assets.

## Q

- [ ] **Q-01 — Canonical backlog and release ordering**
  - Dependency: P-14
  - Acceptance: Make CSV canonical; generated checklist matches IDs and dependencies; pilot and production cannot precede Q gate.

- [ ] **Q-02 — Evidence upload transaction**
  - Dependency: Q-01
  - Acceptance: Test interrupted uploads, duplicate hashes, missing blobs and quarantine; no finding may reference uncommitted evidence.

- [ ] **Q-03 — Parser resource isolation**
  - Dependency: Q-02
  - Acceptance: Test malformed XML, archive traversal, oversized input and decompression limits with synthetic fixtures; reject safely.

- [ ] **Q-04 — Tenant authorization matrix**
  - Dependency: Q-03
  - Acceptance: Test every read, write, export, search and background job with two synthetic tenants; deny cross-tenant identifiers.

- [ ] **Q-05 — Offline model qualification**
  - Dependency: Q-04
  - Acceptance: Record hardware and model version; compare structured extraction against deterministic baseline; invalid output abstains.

- [ ] **Q-06 — Evidence citation verifier**
  - Dependency: Q-05
  - Acceptance: Reject nonexistent evidence IDs, wrong tenant, invalid offsets and stale revisions; preserve original evidence.

- [ ] **Q-07 — Durable review jobs**
  - Dependency: Q-06
  - Acceptance: Inject crash before and after commit; replay yields one logical result; stale workers cannot publish.

- [ ] **Q-08 — Report snapshot consistency**
  - Dependency: Q-07
  - Acceptance: Freeze reviewed finding revisions and evidence hashes; revoked evidence blocks export; retest preserves history.

- [ ] **Q-09 — Privacy and retention**
  - Dependency: Q-08
  - Acceptance: Verify local-only mode with outbound networking disabled; test retention, deletion and backup expiry policies.

- [ ] **Q-10 — Restore and upgrade rehearsal**
  - Dependency: Q-09
  - Acceptance: Restore synthetic backup to clean instance; verify counts and hashes; test migration rollback or forward recovery.

- [ ] **Q-11 — Representative evaluation**
  - Dependency: Q-10
  - Acceptance: Report precision, recall, abstention and confidence intervals per fixture category; distinguish missing evidence from negative results.

- [ ] **Q-12 — Operational release decision**
  - Dependency: Q-11
  - Acceptance: Independent reviewer records exact test logs, unresolved risks, hardware measurements and signed go/no-go; no pilot until approved.

## P

- [ ] **P-15 — Client pilot and operational runbook**
  - Dependency: Q-12
  - Acceptance: Owner approves limited evidence-review pilot; document escalation, incident response, recovery, support and rollback.

- [ ] **P-16 — Independent production acceptance**
  - Dependency: P-15
  - Acceptance: Separate reviewer verifies gates and actual test logs; unresolved high/critical platform risks block release; publish capability limitations.
