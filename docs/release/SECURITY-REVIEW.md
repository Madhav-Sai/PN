# Security regression and review record (M7-10)

**This is not a certification.** It records what was tested, what was found, and what still blocks a release. Reviews so far were done by an independent AI reviewer working from the code (a separate agent with no write access to the product). **A human security review is still required before any client data** (REVIEW-AND-RELEASE.md: "independent security review"; owner decision).

- **Commit:** regression last rerun on `claude/magical-tesla-wk928m`, 2026-12-05 (after P-01..P-14 and the Q gate work; the first run was at 359b9d7, 2026-12-04).
- **Synthetic data only.**

## Release rule

Every open **Critical** or **High** issue blocks a release until it is fixed, or accepted in writing by the owner with a reason. Issues are tracked in the register below, and in `planning/BACKLOG.csv` notes where they belong to a task.

## Automated regression (rerun before every release)

| Check | Command | Result (2026-12-05) |
|---|---|---|
| Unit, lint, types, web build, backlog order | `scripts/check.sh` | 1152 passed, exit 0 |
| Database, row security, migrations up and down | `scripts/check-db.sh -q` | 237 passed, exit 0 |
| Browser flows plus WCAG audit | `scripts/check-web-ui.sh` | 11 PASS |
| Secrets in all history | `scripts/check-secrets.sh` (gitleaks, digest-pinned) | 195 commits, no leaks; planted canary caught |
| Dependency vulnerabilities, SBOM, licenses | `scripts/check-supply-chain.sh` | pip-audit 0, npm audit 0, SBOMs match lockfiles, license inventory current |
| Python static analysis | `uvx --from bandit==1.8.6 bandit -r apps packages` | 48 findings, 0 real (triage below) |
| Cross-tenant, every identified route and every tenant table | `test_q04_…`, `test_p10_…` | none succeeds; no victim data in any response; 0 rows visible in any table |
| Container images | grype, digest-pinned (DEPENDENCIES.md) | API image on Python 3.13.18 (2026-12-04): 0 Critical, 0 High, 7 Medium, 1 Low. pgvector: S-2 |
| Staging network isolation | probes on a running stack (PROGRESS 2026-12-03) | web→db and proxy→db blocked; web→api allowed |
| Restore and crash | `apps.ops.drill` | identical restore; no acknowledged commit lost |
| Logs hold no secrets | sign-in flow on staging, log scan | no passwords, client secret or OAuth codes found |

**Bandit triage:**
- B613 (2, High): bidirectional-control characters inside the regexes that *detect* them (`packages/ai/planning.py`, `packages/domain/redaction.py`). Intended.
- B608 (5, Medium): SQL text built only from module constants and integers (`packages/database/retrieval.py`, `apps/ops/drill.py`). No user input reaches them.
- B103 (2, Medium): the spool's group-writable `2770` directories (`packages/storage/parse_jobs.py`, `apps/parser/worker.py`). This is intended: the API and the parser are different users sharing only the spool group. Files inside are `0640`, created private.
- B105 (3, Low): the check status `"pass"` and the redactor's own keyword lists, not credentials.
- The remaining 36 are Low (subprocess use and imports in the operator tools, partial executable paths for `openssl` and `age`, assert statements). They were reviewed, and none is reachable from requests.

## Threats and evidence

| Threat (design/docs/03) | Controls | Evidence |
|---|---|---|
| Prompt injection in evidence | Evidence is quoted data; only offered IDs accepted; claims checked; no tool dispatch | `tests/test_triage.py`, `test_suggestions.py`, `test_worker_handlers.py`, `test_narrative.py`, `fixtures/ai-eval/v1` |
| Tool misuse or excessive agency | Fixed task types; typed inputs; deterministic policy; no shell or network for workers | `tests/test_policy*.py`, worker and lease integration tests |
| Poisoned retrieval | Approved, hashed, versioned sources; tenant filter before ranking | knowledge and retrieval integration tests |
| Cross-tenant leakage | Composite tenant keys; FORCE RLS; non-owner runtime roles; 404 not 403 | `integration_tests/test_membership_access.py` (tenant tests across every resource) |
| SSRF and egress | Model endpoint must be private and non-numeric; cloud providers disabled; internal networks; parser has no network | `tests/test_ollama_provider.py`, `test_compose_hardening.py`, staging probes |
| Malicious uploads | Type sniffing; size, zip and XML bounds; DOCTYPE refused; isolated sandbox | `tests/test_parser_sandbox.py`, `test_nmap_parser.py`, `test_scanner_report_parsers.py`, `test_scanrunner_parser.py` |
| Secret leakage | Redaction before preview, model and export; QA blocks secrets; log scrubbing | `tests/test_redaction.py`, `test_report_qa.py`, `test_observability.py` |
| Evidence forgery | SHA-256 at upload; immutable objects; append-only tables; hash-chained audit; signed backups | audit chain tests, `tests/test_backup.py`, drill |
| Budget abuse and loops | Reservations; bounded tokens and steps; queue limits | budget integration tests, `tests/test_model_router.py` |
| Supply chain | Lockfiles, SBOM, digest-pinned images, audits | `scripts/check-supply-chain.sh`, DEPENDENCIES.md |
| Worker compromise | Non-root, read-only, no caps, no sockets, no network (parser), fenced leases | `tests/test_compose_hardening.py`, lease tests |
| Duplicate or replayed export | Idempotency keys; per-(finding, project) claims; ledger | export integration tests |
| Authentication and sessions | OIDC with PKCE, state and nonce; opaque database sessions; `__Host-` Secure cookies; CSRF token and Origin check on every write; sign-in never creates users | `integration_tests/test_auth.py`, CSRF tests in `test_membership_access.py`, `tests/test_production_config.py` |
| Insider misuse | Role matrix; separation of duties (reviewer releases, owner approves deletion); append-only audit | `tests/test_permissions.py`; release and deletion tests |
| Lost server or power | Encrypted signed backups; restore drill; crash test; fail-closed stop | `apps/ops/drill.py` results in PROGRESS |

## Issue register

| ID | Severity | Issue | Status / owner |
|---|---|---|---|
| S-1 | High | `python:3.12` base image: CVE-2025-13836 | **Fixed 2026-12-04**: images moved to `python:3.13.18-alpine` (digest-pinned), owner decision; grype on the new API image shows no High or Critical |
| S-2 | High (accepted) | pgvector image: Go standard-library CVEs in `gosu`, which is present but never executed (the database runs as `user: postgres`) | **Accepted by the owner 2026-12-04**; recheck each release |
| S-3 | **High** | No human independent security review yet | **Open. Blocks pilot and client data.** Owner will arrange it once the whole app is ready |
| S-4 | Medium | Web container can reach the internet through its published network | Open; the real reverse proxy as only ingress (M7-04/05) |
| S-5 | Medium | Database connections do not require TLS (`sslmode`) | Open; M7-05 |
| S-6 | Medium | Licenses LGPL, MPL and CC-BY need confirmation | Open; owner or legal |
| S-7 | Low | Operator provisioning grants are not in the audit chain (documented; the spec file is the record) | Accepted for pilot |
| S-8 | Low | Seven tables have RLS enabled but not forced (`memberships`, `audit_chain_heads`, `finding_revisions`, `workers`, `job_outbox`, `task_leases`, `lifecycle_events`) | Open: decide at H-15. Only the owner role, used by migrations, definer functions and the operator, is exempt; application roles are still bound. The P-10 test lists the tenant ones explicitly, so a new unforced table fails the build. |
| S-11 | Medium | A retention purge locks every engagement table, for all tenants, until it commits | Accepted: maintenance-window operation with a 10 s lock timeout (`retention.md`, runbooks) |
| S-12 | Medium | Known redaction misses: a value after `user:pw` followed by another word; bearer tokens made only of lowercase letters | **Fixed for the reported forms, 2026-12-05.** Samba tools' credentials are masked after `-U`, `-Uuser`, `--user[=]`, with `:` or `%`, including a backslash-continued command; `net` only as `net rpc`/`net ads`, and never across `;`, `|` or `&`. Bare lowercase bearer tokens of 20 or more letters are masked, also after `bearer:`. Ordinary text is untouched (`tests/test_redaction.py::test_s12_*`). Other unknown forms may remain. |
| S-13 | Low | The monitor checks that `manifest.sig` exists, not that it verifies | **Fixed 2026-12-05 (after review).** `monitor check --signer KEY.pub` counts a backup only if four conditions hold: its signature verifies; its signed manifest names its own folder (so a replayed old manifest does not count); it has no symbolic links; and every listed encrypted file exists at its signed size. Anything else raises `backup_unverified` (critical). Hashes are checked by `backup verify` and the restore drill (`tests/test_observability.py::test_s13_*`). |
| S-14 | Low | Downgrading 0060 would drop legal holds | Fixed: the downgrade refuses while any hold or pending request exists (tested) |
| S-9 | Low | Engagements never become `active` (no activation step); work is gated by status not stopped or closed | Functional; open |
| S-10 | Info | Nessus and Greenbone adapters checked against synthetic fixtures only | Before relying on them: real sanitized exports |

Later review rounds (P and Q phases, 2026-12-05) found and fixed, among others, the following:

- a model finding validated on the model's own source;
- seven list endpoints that accepted another tenant's identifiers;
- an evidence-locator existence oracle;
- a quadratic import caused by a missing index;
- a pilot gate that one exception could open.

All are recorded in PROGRESS.md.

Findings already fixed in review rounds are recorded in PROGRESS.md. Examples: the CVSS leak, secrets hidden by escaping, duplicate exports, forged backups, filtered Greenbone downloads marked complete, and the shared staging project.
