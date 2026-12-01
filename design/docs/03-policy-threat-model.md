# 03 — Policy, threat model, and security boundaries

## Rules of engagement
Record organization, owner, written authorization reference, exact allowed target identifiers, exclusions, UTC start/end, approved activity classes, restrictions, rate/volume limits, emergency contact, evidence classification, provider policy and retention. Require lead approval of immutable revision. Any revision change invalidates outstanding approvals; expired/revoked authorization blocks new work. Import evidence only into a valid engagement or quarantined draft awaiting scope validation. Private addresses do not prove ownership.

## Action policy
| Class | Examples | Handling |
|---|---|---|
| A0 | Parse synthetic fixture, local deterministic calculation | Allowed for authenticated authorized workspace |
| A1 | Analyze scoped imported evidence, local retrieval, draft finding | Allowed within valid policy and budget |
| A2 | Export report, opt-in cloud processing, external public reference retrieval | Separate destination/data policy and approval where required |
| A3 | Active/intrusive target testing, credential attack, exploit execution, persistence, lateral movement or evasion | Not executable by PN Sentinel; independent authorized analyst workflow; import approved results |
| A4 | Unrestricted shell, arbitrary model-generated scripts, policy/credential manipulation | Always deny |

Policy decisions are made by code, not prompt text. Verify tenant, role, engagement, revision, time, permitted job type, asset scope, data sensitivity, destination, budget, stop flag and approval status at proposal, queue and worker acquisition; recheck before external side effects. Canonicalize IP/CIDR/URL/hostname using vetted parsers, handle IPv4/IPv6, aliases and ambiguity. Reject unknown schemes, embedded credentials, redirects or resolution changes that violate approved destinations. Deny target network access from MVP workers. Never auto-expand scope based on new discovered hosts or references.

Approval binds action type, canonical input hash, scope revision, requester, reviewer, expiry and one-time use. Separate reviewer for sensitive exports where possible. Scope modification requires reapproval. Stop is durable at engagement and global levels, visible in UI, worker checks and API; resumption requires fresh authorization review.

## Threat register
| Threat | Control / verification |
|---|---|
| Indirect prompt injection in HTML, logs, PDF, tool output | Treat content as data, structured extraction, isolate system instructions, no automatic tool dispatch; test malicious embedded directives |
| Tool misuse / excessive agency | Fixed capability registry; typed arguments; reject unknown actions/fields; deterministic authorization; no shell |
| Poisoned memory or RAG | Curated source approval, checksum and version; tenant filters before retrieval; quarantine untrusted uploads; separate instructions from content |
| Cross-tenant leakage | Composite tenant keys, RLS with non-owner roles, object access checks; test all endpoints and vector retrieval |
| SSRF and egress | Private network isolation; deny unknown outbound destinations; reject user-controlled callback URLs; enforce allowlist at proxy |
| Malicious uploads | MIME and magic validation, archive limits, no symlinks/path traversal, isolated parser, disable XML external entities, render safely |
| Secret leakage | Vault or OS secret store; redact model inputs/logs; exclude raw credentials from model; client-controlled provider policy |
| Evidence forgery | Original bytes hash, immutable storage, provenance, versioned annotations; no invented screenshots |
| Unbounded loops / budget abuse | Hard steps/time/tokens/output/job limits; cost reservation; queue fairness; rate-limit login and jobs |
| Supply chain | Lockfiles, dependency scanning, SBOM, pinned image digests, signed builds; audit adapters before activation |
| Worker compromise | Least privilege, isolated container/VM, no host sockets, no privileged mode, read-only filesystem except scratch, resource limits |
| Replay/duplicate export | Approval nonce, idempotency and external reconciliation; verify webhook signatures if later enabled |
| Insider misuse | RBAC, separation of duties, append-only audit, access reviews and alerts |
| Lost server / power failure | Encrypted storage and backup; restore test; job recovery and fail-closed stop |

## Data handling
Classification: public, internal, confidential, restricted. Default client artifacts confidential; credentials and personal data restricted. Cloud processing disabled unless approved by data owner, engagement policy and operator; never send restricted content, full raw artifacts or secrets by default. Redaction is not infallible: show outbound preview for sensitive data and reject ambiguous cases. Encrypt in transit and at rest; keys distinct from backups. Define retention by contract; deletion covers raw/derived artifacts, embeddings, cached results and backup expiry. Keep only minimal lawful audit tombstones. Separate tenant caches and model traces. No learning from customer data by default.

## Platform security baseline
OIDC/MFA, secure cookies, CSRF protection, restrictive CSP, input schemas, pagination and limits, passwordless/service identity where possible, dependency and container scans, secret scanning, protected branches, code review, sanitized errors and log correlation. Never use a shared admin token for workers. Independent security review before external exposure. Red-team feature is a planning/observation/detection review workspace, not autonomous compromise. Consult contractual and legal requirements for each engagement; this plan is not a legal authorization document.
