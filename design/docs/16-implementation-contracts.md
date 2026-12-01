# Implementation contracts and failure semantics

Scope: evidence-centered authorized assessment review only. No target-facing execution. Use synthetic fixtures before client data.

## Core invariants
- Tenant identity derives from authenticated server context, never a submitted tenant ID. Background jobs carry scoped identity and recheck authorization at execution and publication.
- Raw evidence is immutable while retained; derived summaries carry source ID, revision, digest and exact locator. Deletion or revocation invalidates dependent drafts and export eligibility. Retention and legal holds are explicit policies.
- Uploads enter quarantine, are bounded by size and parser limits, and become visible only after blob integrity and metadata commit. Reconcile orphaned blobs and incomplete uploads separately.
- A finding is a hypothesis until an analyst approves evidence and applicability. Unknown, blocked, not tested and negative are distinct states. AI cannot change approval status.
- Report exports use immutable snapshots of approved revisions, not mutable live queries. Recheck revocation before publishing. Never invent proof.

## Failure matrix
| Failure | Required behavior | Test |
|---|---|---|
| Model unavailable | Rule-only review; visible degraded state | Disable provider |
| Invalid structured output | Reject and abstain; bounded retry | Malformed fixture |
| Worker dies after commit | Idempotent replay | Kill worker at commit boundary |
| Disk full | Reject new upload; preserve committed evidence | Quota fixture |
| Evidence revoked | Invalidate draft/export eligibility | Revoke after approval |
| Tenant mismatch | Deny without exposing existence | Two-tenant fixture |
| Parser timeout | Quarantine and record failure | Synthetic slow parser |
| Restore fails | Stop release; retain prior backup | Corrupt backup fixture |

## Minimum API semantics
Use explicit revision numbers for mutable review objects; stale writes return conflict. Idempotency keys are scoped to tenant, operation and request digest. Same key with different payload is a conflict. Error responses carry stable code and correlation ID, not secrets or raw exception text. List endpoints use bounded pagination. Export jobs are asynchronous and expose status, snapshot ID and failure reason. Audit events include actor, action, object revision, outcome and timestamp.

## Evaluation protocol
Freeze fixture versions and labels before evaluation. Separate tuning and holdout data. Report per-category precision, recall, abstention, unsupported claims and coverage limitations. Include negative examples, ambiguous fingerprints and patched-version examples. Record model digest, quantization, prompt version, hardware, elapsed time and peak memory. Compare against deterministic baseline. No accuracy claim without measured results.

## Release order
Q-01 through Q-12 follow P-14 and precede P-15 pilot and P-16 production acceptance. Earlier gates remain mandatory. A failed gate blocks release, not just a warning. Record owner, reviewer, test commands, output and residual risks.
