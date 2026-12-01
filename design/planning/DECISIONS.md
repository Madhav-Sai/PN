# Decision log and unresolved items

| ADR | Proposed decision | Rationale / reconsider when |
|---|---|---|
| ADR-001 | Name PN Sentinel by PentestNotes | Working name only; check brand/domain/trademark before public launch |
| ADR-002 | Local-first; no mandatory cloud | User cost goal; hardware and model benchmark pending |
| ADR-003 | Network VAPT evidence copilot first | Aligns with experience and ScanRunner; confirm actual export compatibility |
| ADR-004 | Modular monolith + isolated analysis worker | Reduce complexity; scale after measurement |
| ADR-005 | Postgres outbox before Redis/Celery | Simpler initial stack; measure throughput |
| ADR-006 | LangGraph for bounded orchestration | Durable approvals/checkpoints; verify exact library API |
| ADR-007 | Postgres/pgvector; no Neo4j initially | Simpler deployment; graph needs measured later |
| ADR-008 | SysReptor for draft reports, Markdown fallback | Avoid redundant report platform; API version/template unknown |
| ADR-009 | Imported evidence and supervised review, not autonomous compromise | Enforced safety and client governance; separate analyst testing |
| ADR-010 | Synthetic-only first, no production client data | Establish controls before deployment |
| ADR-011 | Private deployment; no public exposure | Home lab risk and confidentiality |
| ADR-012 | OIDC for authentication | Avoid custom auth; select provider before M1 |

## Decisions to confirm
- Dell server CPU/RAM/storage/OS and Mac available unified memory; power reliability and backup destination.
- Actual ScanRunner repository and machine-readable output; SysReptor version, available API/auth and report design.
- Identity provider choice, storage approach, supported local models and licensing, initial methodology versions and source usage rights.
- Scope/authorization workflow suitable for professional engagements, tenant retention and cloud provider policy; who can approve exports.
- Pilot dataset and performance baseline; whether any client data may ever be processed on home infrastructure.
- Final product name, license, commercial model and public deployment only after security review.

## Risks
| Risk | Mitigation |
|---|---|
| Local model too slow or weak | Benchmark; rule-only fallback; small models; opt-in approved provider later |
| Scope creep | Milestone gates; focus MVP on one import-to-report slice |
| False positives/negatives | Labeled fixtures, independent evidence, manual review, honest limitations |
| Server outage | UPS, durable outbox/checkpoints, backup restore |
| Confidential data leakage | Tenant isolation, redaction, offline default, egress policy |
| Integration mismatch | Verify versions; adapters and fallback |
| Untrusted artifacts/model output | Sandbox, schema validation, deterministic policy |
| Unverified cost estimates | Measure hardware and actual model/provider usage before spending |

All ADRs are proposed unless explicitly accepted during implementation. No repository inspection, model benchmark, deployment or security audit performed during blueprint creation.
