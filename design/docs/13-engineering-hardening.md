# Engineering hardening and failure recovery

## Architecture decision: boring core, optional intelligence
Use a modular monolith and separate restricted parser worker. PostgreSQL is authoritative; Redis/Valkey is disposable queue acceleration, not the source of truth. Do not require a graph database, GPU, cloud account or paid API to start. Mock provider is mandatory for CI. Local model availability is not a prerequisite for manual evidence review or report export. Add dependencies only after a measured need. The MVP is evidence ingestion and analysis; active target execution is not implemented or promised. Preserve existing policy A0–A4.

## Failure register and response
| Failure | Detection | Response | Verification |
|---|---|---|---|
| Model malformed output | JSON schema failure | One bounded repair attempt, then manual queue | Invalid fixture never creates finding |
| Hallucinated citation | Evidence ID not in authorized snapshot | Reject draft, preserve reason | Unknown ID rejected |
| Model unavailable | Timeout or health check | Circuit breaker; manual mode | Disconnect model during run |
| Repeated reasoning | Identical normalized task/state fingerprint | Stop and request review | Replay repeated proposals |
| Model drift | Version or digest change | Re-run holdout before promotion | Compare versioned metrics |
| Power loss | Expired lease on restart | Reconcile committed work; do not repeat external effects | Kill worker during commit |
| Queue lost | Database pending records remain | Rebuild queue from outbox | Flush disposable test queue |
| Disk full | Free space threshold and write error | Pause imports; preserve committed evidence | Inject storage failure |
| Database unavailable | Connection failure | Fail closed; read-only status where safe | Disconnect test DB |
| Export timeout | Unknown external result | Reconcile by stable export ID before retry | Mock timeout after remote commit |
| Parser crash | Exit status or deadline | Quarantine artifact, no partial promotion | Malformed fixture |
| Stale approval | Scope revision or expiry mismatch | Reject; require new approval | Race revocation against queued work |
| Confidentiality violation | Policy or outbound preview rejection | Block transfer, record minimal audit | Synthetic secret canary |
| Model cost spike | Atomic reservation exceeds cap | Deny paid request, manual/local fallback | Concurrent budget race |
| Concurrent analyst edit | Version mismatch | Return conflict, preserve both drafts | Two edits same version |
| Missing tool | Adapter health failure | Disable capability, show blocked coverage | Remove mock adapter |

## Reliability invariants
Use transactionally committed state transitions with expected version, unique task idempotency keys and transactional outbox. Workers claim leases with fencing tokens; stale workers cannot commit. Retry only transient failures, with bounded exponential backoff and jitter. External exports are at-least-once with reconciliation, never claim exactly-once delivery. Check stop and policy at each side-effect boundary. An emergency stop blocks new work and requests cancellation of in-flight jobs; show any action that cannot be recalled. Recovery requires operator review for ambiguous side effects.

## Capacity and degraded modes
Measure hardware first. Start with one model request and one parser job concurrently; tune using measured RAM, latency and queue depth. Reserve disk for DB and logs; cap upload size, decompression ratio, extracted bytes, pages, parsing time and per-tenant storage. Set warning at 80% and pause new imports at 90% disk utilization as initial configurable defaults. Do not silently truncate evidence; record limits and mark coverage blocked. Offline mode retains import, deterministic validation, manual review and report templates. No silent cloud fallback.

## Evidence lifecycle
Quarantine -> validate -> immutable raw artifact -> normalized observation -> candidate -> analyst decision -> frozen report snapshot. Hash original bytes, record parser version and source offsets, verify object integrity before export. Redaction creates derived artifact; never mutate raw. A citation proves provenance, not truth: reviewer must assess applicability. Revoked evidence invalidates dependent drafts and triggers review of released reports. No cross-client training.

## Operational readiness
Set initial pilot objectives: RPO 24h, RTO 4h, measured via restore drill; these are targets, not guarantees. Back up DB, objects and configuration consistently; keep encrypted backup off host and separate recovery keys. Test restore into isolated environment. Pin images and dependencies; maintain SBOM and license inventory. Test migration against representative backup, define forward fix or restore for irreversible migrations. Private ingress only until independent security review. Document incident response: stop, preserve audit, isolate, assess exposure, notify according to contract, rotate secrets, restore and review.
