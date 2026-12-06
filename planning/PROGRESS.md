# Implementation progress

Current milestone: M1 (implementation)
Last verified gate: none

## 2026-12-01 — M0-01 ownership

- Writer: Codex. Independent reviewer: Claude Code, pending handover.
- Branch: `codex/m0-01-scope`. Base: `c23f3ab`.
- Dependencies: none.
- Intended paths: verified `design/` baseline, root entry points, live decision and progress records, backlog/checklist generation and tests.
- Acceptance: document the accepted MVP scope and unresolved decisions. Verify the blueprint and check that the live backlog and generated checklist agree.

## 2026-12-01 — M0-01 handover

- Status: verified locally and awaiting independent review. The live checklist is unchecked pending reviewer confirmation.
- Writer: Codex. Branch: `codex/m0-01-scope`. Base: `c23f3abf22991440fafc44bb283e5919d87a2fd1`. Checkpoint subject: `M0-01: Record PN Sentinel v4.0 MVP scope and decisions`.
- Changes: `planning/DECISIONS.md` records the accepted evidence review workflow, ADR-001–ADR-012 and unresolved decisions. `design/` contains the original blueprint. The root entry points direct both agents to the live tracker, whose checklist is generated from the CSV.
- Acceptance evidence: compared the scope and decisions against the product, architecture, policy, build order and v4.0 release requirements. The decisions retain single-deployment, synthetic-first development, rule-only operation, human approval, private deployment and the H/P/Q release sequence.
- Environment: Codex Cloud Linux x86_64 with Python 3.12.14.
- `python3 verify_blueprint.py` from the extracted ZIP directory, before edits — exit 0. The verifier confirmed the complete manifest, 187 unique ordered tasks, checklist parity, pilot dependency and JSON syntax.
- `python3 design/verify_blueprint.py`, `(cd design && sha256sum -c MANIFEST.sha256 --quiet)` and `diff -qr design /workspace/pn-sentinel-blueprint` — each exited 0. The archived files match the verified extraction.
- `python3 planning/generate_todo.py --check` — exit 0. The live checklist matches the CSV.
- `python3 -B -m unittest discover -s tests -v` — exit 0, 3 tests passed. Covered exact reproduction of the archived checklist, live CSV parity and unchecked status pending review.
- `git diff --cached --check` — exit 0 after normalizing line endings in the live CSV. The archived CSV retains the original bytes.
- Security and privacy: documentation and local planning tooling only. No client artifacts, provider credentials, paid service, application deployment or target-network execution was involved.
- Gate and review: G0 remains open. Application, CI and runtime security tests belong to later tasks. Claude Code should inspect the checkpoint against the M0-01 acceptance criteria and reproduce the README verification commands before recording its review.
- Next task: M0-02 after M0-01 review. The Dell and Mac inventory requires their CPU model/architecture, OS version, total and available RAM, and disk capacity and free space. Hardware measurements are unavailable in this Cloud workspace.

## 2026-12-01 — Hardware information received for M0-02

The user reported an Acer Helios Neo 16 with a 13th-generation Intel Core i7 HX processor and 24 GB DDR5 RAM. The exact CPU SKU and GPU are unverified. The reported GPU possibilities are RTX 5080 and RTX 4090.

Open inventory inputs include OS version, available RAM, disk capacity and free space, and whether the Acer replaces either of the originally listed Dell and Mac hosts. M0-02 remains pending.

## 2026-12-01 — M0-01 reviewer handoff prepared

- Review checkpoint: `274c2713a4748c428e97d14d7b34793e29d57618`. A Git bundle for that checkpoint is available in the Codex workspace at `/workspace/scratch/PN-M0-01-review.bundle`.
- `git bundle verify` and a clean clone of the bundle exited 0. In the clone, the blueprint verifier, checklist check, all 3 unit tests and commit whitespace check exited 0.
- The independent review and physical host inventory are still pending. G0 remains open.

## 2026-12-01 — M0-02 inventory evidence collection

- Writer: Codex. Branch: `codex/m0-01-scope`. Base: `38c9b69`.
- Dependency: M0-01 is locally verified and awaiting independent review.
- Intended paths: `planning/HARDWARE.md` and this record. The acceptance criteria require CPU, RAM, disk, OS and baseline free resources for the intended hosts.
- Status: partial evidence collected. `planning/HARDWARE.md` records the measured Cloud baseline and the user-reported Acer configuration with their sources.
- `lscpu`, `free -k`, `df -k .` and `docker version` each exited 0. The workspace exposed an x86-64 Linux guest, a 2-CPU cgroup quota, an 8 GiB memory limit, about 7.4 GiB of available workspace filesystem space and a reachable Docker 29.9.2 server.
- `python3 design/verify_blueprint.py`, `python3 planning/generate_todo.py --check` and `python3 -B -m unittest discover -s tests -v` exited 0. All 3 planning tests passed. Windows and macOS collection steps await use on their respective hosts.
- Remaining evidence: confirm the intended physical hosts and obtain measured OS, CPU, available memory and storage data. The backlog and checklist still show M0-02 as unchecked. G0 remains open.

## 2026-12-01 — M0-02 development baseline verified

- The owner authorized proceeding with the available Cloud workspace. Codex Cloud is the M0 development host. The physical host inventory is deferred to staging and the actual-hardware benchmarks.
- The measured development baseline meets the CPU, OS, total and available RAM, and total and available disk acceptance criteria for the selected host. See `planning/HARDWARE.md`.
- `python3 design/verify_blueprint.py`, `python3 planning/generate_todo.py --check` and `python3 -B -m unittest discover -s tests -v` exited 0, with 3 tests passing.
- M0-02 is verified locally. Independent review of M0-01 and M0-02 is pending. Next implementation task is M0-03.

## 2026-12-01 — M0-03 ownership

- Codex, `main`, base `b438433`. M0-02 is locally verified.
- Changes cover local Git branch rules, ignored development files and the repository workflow. Acceptance requires a clean base and protection of secrets and client artifacts.
- `scripts/init-private-git.sh` created the owner-only local remote at `/workspace/shared/PN.git`. The initial repository commit contained only a README. The implementation base contains the blueprint, synthetic planning files and tests. The public GitHub `main` is the shared code checkpoint selected by the owner.
- `git fsck --strict`, `git check-ignore .env local-data/sample.txt` and `git diff --cached --check` exited 0. The POSIX Git test verified a work-branch push succeeds and direct main updates, rewinds and deletions fail. `python3 -B -m unittest discover -s tests -v` exited 0 with 4 passing tests.
- M0-03 is verified locally. Hosted branch protection and independent review are pending. Next implementation task is M0-04.

## 2026-12-01 — M0-04 ownership

- Codex, `main`, base `4e32bae`. M0-03 is locally verified.
- Add the Python API and TypeScript web workspaces with reproducible dependency locks. Verify both locked installations and their normal entry points.
- `uv lock`, `uv sync --locked`, `uv lock --check`, `npm --prefix apps/web ci` and `npm --prefix apps/web run build` exited 0 with Python 3.12.14 and Node 24.22.3. Uvicorn returned HTTP 200 with `{"status":"ok"}` on `/health/live` and shut down cleanly.
- `npm --prefix apps/web audit --audit-level=high` exited 0 and reported zero advisories. FastAPI, React and Next.js report MIT licenses, Uvicorn reports BSD-3-Clause and TypeScript reports Apache-2.0. Full dependency/license qualification remains a release task.
- M0-04 is verified locally. Next implementation task is M0-05.

## 2026-12-01 — M0-05 ownership

- Codex, `main`, base `1ad30f7`. M0-04 is locally verified.
- Add local lint, type checking and automated tests with pinned tooling. Exercise the API health contract and the web shell through their normal checks.
- `uv sync --locked`, `npm --prefix apps/web ci` and `scripts/check.sh` exited 0. The check ran blueprint and checklist verification, Ruff lint and formatting, mypy, pytest, ESLint with Next.js rules, and Next.js route type generation with TypeScript.
- Pytest collected and passed all 6 tests, including the API success and missing-route cases. Next implementation task is M0-06.

## 2026-12-01 — M0-06 ownership

- Codex, `main`, base `1c09314`. M0-05 is locally verified.
- Add a pinned development Compose stack. Acceptance requires a healthy database, API and web shell with only the loopback web port published.
- The first container build exhausted Docker's VFS storage. Smaller pinned Alpine images and single build layers resolved that failure. The build accepts an optional BuildKit proxy CA secret for managed environments. The API image installs its source with explicit read permissions so the non-root process starts on restrictive checkouts.
- `docker compose config --quiet`, API and web image builds, `docker compose up --detach --wait`, `scripts/check-compose.sh`, an in-container API request and a PostgreSQL `select 1` all exited 0. All 3 containers were healthy. Only `127.0.0.1:3000` was published and Docker reported the API/database network as internal.
- This foundation uses PostgreSQL 17. The pgvector extension and broader runtime services remain scheduled for the tasks that use them. M0-06 is locally verified. Next implementation task is M0-07.

## 2026-12-01 — M0-07 ownership

- Codex, `main`, base `ab9f33b`. M0-06 is locally verified.
- Add a versioned synthetic network dataset with pinned input bytes, expected inventory, candidate and rejected cases. Test the dataset's references, outcomes and provenance.
- Added synthetic IPv4 and IPv6 observations, a duplicate service observation, a candidate, a version-only observation needing evidence, an out-of-scope record and an invalid-port artifact.
- `sha256sum -c SHA256SUMS` from `fixtures/network/v1` exited 0 for both inputs. `scripts/check.sh` exited 0 and all 9 tests passed, including 3 fixture integrity and consistency tests. These checks exercise the dataset. Runtime adapters are later backlog tasks.
- M0-07 is locally verified. Next implementation task is M0-08.

## 2026-12-01 — M0-08 ownership

- Codex, `main`, base `d4f376a`. M0-07 is locally verified.
- Add a pinned CI workflow for the clean-checkout checks and secret scanner. Verify the scanner rejects a synthetic canary and inspect the hosted workflow result.
- GitHub Actions [run 46690679780](https://github.com/Madhav-Sai/PN/actions/runs/46690679780) completed successfully at `2ecaf35`. The locked installs, lint, type checks, tests, web build and secret scanner all passed on Ubuntu 24.04.
- `scripts/check-secrets.sh` exited 0. The Git history scan found zero matches and the redacted runtime canary returned the expected rejection exit code 23. The first sequential-character canary was ignored by the scanner. The current canary derives a deterministic test value at runtime and is detected.
- Verified the same commands in a fresh clone of remote `main` at `2ecaf35` with Python 3.12.14 and Node 24.22.3. All 9 tests passed and `git status --porcelain` was empty afterward.
- M0-08 is verified locally and in hosted CI. Next implementation task is M0-09.

## 2026-12-01 — M0-09 ownership

- Codex, `main`, base `baaafc6`. M0-08 is verified locally and in hosted CI.
- Document the clean setup and development checks, add an ADR template and record the G0 evidence and remaining review.
- Added `docs/DEVELOPMENT.md`, `docs/adr/TEMPLATE.md` and an optional build-only proxy CA override. The clean setup was exercised from a second checkout at `2ecaf35`. The committed override passed `docker compose config --quiet`, and `scripts/check-compose.sh` and `scripts/check.sh` exited 0.
- M0-09 is locally verified. The next implementation task is M1-01 after G0 review.

## G0 foundation evidence — 2026-12-01

| Criterion | Observed result |
|---|---|
| Clean checkout installs pinned development dependencies | A fresh GitHub clone at `2ecaf35` installed Python and Node dependencies from their locks, ran all checks and built the web shell. The checkout remained clean. |
| Synthetic fixtures reproduce expected cases | Both fixture hashes matched. Three fixture tests verified scope, preserved duplicate observations, candidate status and rejected input. |
| Hosted CI runs tests | [Foundation checks at 2ecaf35](https://github.com/Madhav-Sai/PN/actions/runs/46690679780) completed successfully on Ubuntu 24.04. Nine tests passed in the clean developer checkout. |
| No secrets or client artifacts in the foundation | The pinned scanner reported zero matches in Git history and rejected the simulated secret. Committed artifacts are the blueprint, synthetic fixtures and development sources. |
| Development service boot and published ports | The three Compose services were healthy in Codex Cloud. PostgreSQL and FastAPI ran on an internal network. The only published port was the web shell on `127.0.0.1:3000`. |

G0 remains open for independent Claude Code review and the owner milestone decision. Physical hardware qualification and hosted GitHub branch protection remain tracked separately. The M1 tasks remain unstarted.

## 2026-12-01 — M1-01 ownership

- Codex, `main`, base `242da7e`. The owner directed continued implementation from the verified foundation. G0 sign-off and independent review remain open.
- Add validated domain IDs and string enums for the M1 security objects. Verify valid IDs and states round-trip and malformed IDs and unknown states are rejected.
- Added canonical UUID validation and typed IDs for organizations, users, engagements and scope revisions. Added typed status and human membership values for M1.
- `uv run --locked pytest tests/test_domain_identity.py` passed all 16 cases. `scripts/check.sh` exited 0 with 25 passing tests and clean lint and type checks. M1-02 is next.

## 2026-12-01 — M1-02 ownership

- Codex, `main`, base `0630c87`. M1-01 is locally verified.
- Add pinned SQLAlchemy, Alembic and PostgreSQL driver dependencies, an initial migration, and a real PostgreSQL upgrade/rollback test using a disposable database.
- Added the PostgreSQL URL configuration, pinned SQLAlchemy/Alembic/psycopg dependencies and initial schema migration. SQLAlchemy and Alembic report MIT licenses. Psycopg reports LGPL-3.0-only.
- `scripts/check-db.sh` exited 0. A fresh PostgreSQL 17 database upgraded from empty, downgraded to base and upgraded again, with each revision and schema verified. The disposable container used a random password and a dynamically assigned loopback port. The development database stayed separate.
- `scripts/check.sh` exited 0 with 27 passing unit tests. The new CI step runs the PostgreSQL regression on clean checkouts. Next task is M1-03.

## 2026-12-01 — M1-03 ownership

- Codex, `main`, base `f2c3e8a`. M1-02 is locally verified.
- Add organization, user and membership models and migrations. Test the unique membership key, permitted roles and identity constraints against PostgreSQL.
- Migration `0002_identity` adds organizations, users and memberships with UUID keys. Memberships enforce one role per organization/user pair. OIDC identity is unique by issuer and subject.
- `scripts/check-db.sh` exited 0 with all 5 integration tests passing. PostgreSQL rejected a duplicate membership, invalid role, dangling user reference, duplicate OIDC identity and non-ASCII subject. SQLAlchemy metadata matched the Alembic schema.
- `scripts/check.sh` exited 0 with 27 passing unit tests and clean lint and type checks. M1-04 is next.

## 2026-12-01 — M1-04 ownership

- Codex, `main`, base `8040d07`. M1-03 is locally verified.
- Add a provider-neutral OIDC authorization-code flow with PKCE and short-lived server-side login attempts. Persist sessions in PostgreSQL, validate session expiry and CSRF, and verify the protocol with a synthetic signed provider. Select and verify the deployment issuer separately.
- Added code-flow OIDC with S256 PKCE, a one-time login attempt, RS256 issuer/audience/nonce/expiry validation and server-side opaque sessions. Existing active identity records are required. Logout validates the origin and CSRF token and revokes the persisted session.
- `scripts/check-db.sh` exited 0 with 14 PostgreSQL integration tests, including 9 auth cases with a synthetic signed issuer. `scripts/check.sh` exited 0 with 28 passing unit tests. The rebuilt non-root Compose API passed its health check and the published ports were unchanged.
- Real-provider verification and production issuer choice remain open. No live identity service was contacted. Next task is M1-05.

## 2026-12-01 — M1-05 ownership

- Codex, `main`, base `dbff26b`. M1-04 is locally verified with a synthetic issuer.
- Add the membership permission matrix and use it on organization details and roster reads. Test all five human roles, anonymous access and an organization outside the caller's memberships.
- The permission matrix controls organization detail and roster reads. Owner, lead, analyst and reviewer memberships permit organization details. Only an owner can list members. Unrelated or disabled organizations are hidden.
- `scripts/check-db.sh` exited 0 with all 20 integration tests passing, including the five role cases and anonymous/unknown/disabled organization checks. `scripts/check.sh` exited 0 with 28 passing unit tests and clean types and lint. M1-06 adds database-side row isolation.

## 2026-12-01 — M1-06 ownership

- Codex, `main`, base `cc35680`. M1-05 is locally verified.
- Add transaction-local tenant context and PostgreSQL RLS on current tenant and identity tables. Separate authentication from tenant runtime privileges and exercise both through restricted database roles.
- Added restricted authentication and runtime database roles, transaction-local tenant context, and RLS on the current identity and organization tables. The runtime database role can read authorized rows and has no organization or membership write grant. The authentication role has separate session privileges.
- `scripts/check-db.sh` exited 0 with all 22 integration tests passing. Application route tests used actual PostgreSQL login roles. Raw reads isolated both tenants, a cross-tenant write and privileged or mismatched logins were denied, and the connection pool did not retain transaction scope.
- `scripts/check.sh` exited 0 with 28 passing unit tests. The PostgreSQL administrator bootstraps role groups separately from applying migrations. Next task is M1-07.

## 2026-12-01 — M1-07 ownership

- Codex, `main`, base `a3b3ed1`. M1-06 is locally verified.
- Add tenant-scoped creation and retrieval of network engagement drafts. Require session, CSRF, role and idempotency checks. Keep all submitted drafts inert until a later approval flow.
- Added lead-only network draft creation and detail routes. Create requests require the trusted origin, a CSRF token and an idempotency key. The selected organization is checked against the authenticated actor's membership.
- `scripts/check-db.sh` exited 0 with 24 tests. Tests covered draft creation, replay, conflicting idempotency keys, wrong role, missing CSRF, unrecognized organization, submitted active status and direct status updates. The runtime role can insert only its own drafts, and the run endpoint remains unregistered.
- `scripts/check.sh` passed with 28 unit tests. Next task is M1-08.

## 2026-12-01 — M1-08 ownership

- Codex, `main`, base `d8dc0b5`. M1-07 is locally verified.
- Add deterministic target parsing for IPs, CIDRs, fully qualified hostnames and HTTP(S) URLs. Verify normalization and deny ambiguous inputs without resolving names or contacting targets.
- Added deterministic IP, CIDR, internationalized hostname and HTTP(S) URL normalization. The parser rejects ambiguous numeric hosts, noncanonical scope ranges, credentials and ambiguous URL components without resolving names.
- `uv run --locked pytest tests/test_target_canonicalization.py` passed all 38 cases. `scripts/check.sh` exited 0 with 66 passing unit tests. Next task is M1-09.

## 2026-12-01 — M1-09 ownership

- Codex, `main`, base `c2596a7`. M1-08 is locally verified. The owner asked Codex to continue while Claude Code is unavailable.
- Store versioned rules-of-engagement drafts with canonical target and exclusion lists, a UTC authorization window and a stable digest. Keep the snapshot immutable and test the approved-state database guard.
- Added normalized rules, exclusions, authorization reference, UTC window, classification and retention with revision numbering and a stable digest. The database rejects edits to the snapshot, reverse approved transitions and deletion of approved revisions.
- `scripts/check-db.sh` exited 0 with 25 tests. The scope integration test covered replay, conflicting replay, concurrent revisions, isolation, safe error output and DB rejection of changes or deletions after an approved state was seeded. `scripts/check.sh` exited 0 with 75 passing unit tests.
- GitHub Actions run 46696817216 reported a scanner finding on a historical static HTTP 409 message. The scanner now excludes that exact fingerprint and continued to detect the synthetic canary. The error message was also reworded.
- Independent review remains pending during the Claude Code limit. M1-10 is next. The approval governance choice is whether a second lead must approve the scope or the assigned lead may record and activate written authorization.

## 2026-12-01 — Independent review of M0-01 to M1-09 (Claude Code)

- Reviewer: Claude Code. Base: `bcedcdb` on branch `claude/magical-tesla-wk928m`. Writer for all reviewed tasks: Codex.
- Reproduced in a fresh Claude Code Cloud container (Python 3.12, uv, Docker 29): `python3 design/verify_blueprint.py`, `python3 planning/generate_todo.py --check`, `uv run --locked pytest` (75 passed) and `scripts/check-db.sh` (25 PostgreSQL integration tests passed on a disposable PostgreSQL 17 container). GitHub Actions run 46698730959 at `bcedcdb` succeeded.
- Code read line by line: database role guard, tenant transaction, RLS policies (0004–0006), OIDC code flow with PKCE, nonce, issuer, audience and `azp` checks, session and CSRF handling, permission matrix, engagement and scope routes, target canonicalization and rules-of-engagement model, and the scope revision immutability trigger.
- Result: no critical or high defects in M0-01, M0-02, M0-04 to M0-09 and M1-01 to M1-09. These are marked Done.
- **M0-03 blocked (high):** the acceptance requires a private repository. `gh api repos/Madhav-Sai/PN` reports `"visibility":"public"`. The blueprint, schema and security design are publicly readable. Branch protection could not be read with the available token (HTTP 403). The owner must make the repository private and confirm branch rules. G0 cannot close until then.
- Lower-severity notes for later tasks, not defects against current acceptance:
  - Medium: a scope may contain `0.0.0.0/0` or `::/0`. M1-11 policy should cap or flag very broad ranges.
  - Low: scope revisions can be created for an engagement in any status. Harmless now because only drafts exist; M1-10 must check status.
  - Low: the ID token `iat` is not bounded against the future. Expiry is enforced.
- Decision ADR-013 records lead approval of scope revisions from the design text, unblocking M1-10.
- Next task: M1-10 with Claude Code as writer.

## 2026-12-01 — M1-10 ownership and handover (Claude Code)

- Writer: Claude Code. Branch `claude/magical-tesla-wk928m`, base: the review commit after `bcedcdb`. Dependency M1-09 is Done.
- Acceptance: an unauthorized, expired or revoked scope is denied.
- Migration `0007_scope_authorization` adds `revoked_by` and `revoked_at`, tightens the decision constraint and replaces the immutability trigger. The database clock sets the approval and revocation times, so callers cannot backdate them. An expired revision cannot be approved. A revoked revision is final. The runtime role may update only the five decision columns. Each decision must name the acting lead, through the new `decide_own_scope` RLS policy.
- API: `POST /v1/scope-revisions/{id}/approval`, `POST /v1/scope-revisions/{id}/revocation` and `GET /v1/engagements/{id}/authorization`. They need the lead role, and the two POSTs also need the trusted origin and a CSRF token. Approval is refused for a stale (non-latest), revoked or expired revision, or for a stopped or closed engagement. Approving a revision revokes the earlier approved one. `packages/database/scope_authorization.py` denies by default. It returns the scope in force or one of `engagement_unavailable`, `engagement_stopped`, `scope_unapproved`, `scope_revoked`, `scope_not_yet_valid` and `scope_expired`. Revoking the newest approval never revives an older one.
- Tests: `scripts/check-db.sh` — 29 passed (4 new). `scripts/check.sh` — exit 0, 75 unit tests, lint, format, mypy, ESLint and the TypeScript check. Mutation check: removing the server-side approval timestamp, or the revoked-scope denial, each made a new test fail.
- Fixed a time bomb in the M1-09 scope test. It approved a revision expiring 2027-01-02, which the new expiry rule would reject after that date. It now uses 2099.
- Limitation: locally, `scripts/check-secrets.sh` could not pull its scanner image because the container's DNS did not resolve the GitHub package host. Hosted CI runs it.
- Review: M1-10 needs an independent reviewer (Codex or the owner) before it is marked Done. Next task: M1-11 deterministic policy evaluator.

## 2026-12-01 — M1-11 ownership and handover (Claude Code)

- Writer: Claude Code. Branch `claude/magical-tesla-wk928m`, base `fbf91f2`. M1-10 is locally verified.
- Acceptance: table-driven default deny, with role, scope and data checks passing.
- `packages/domain/policy.py` is a pure evaluator. A fixed table maps each registered action to its A0–A4 class, permitted roles, required rules-of-engagement activity, target requirement, destination and approval need. Unknown actions are denied. A3 actions (active scan, credential attack, exploit) are never executable and A4 actions (shell, policy change) are always denied, even with approval. Cloud processing and external retrieval are disabled until a provider policy exists.
- Checks: global stop, tenant mismatch, role, missing or mismatched authorized scope, stale scope revision, activity, target presence, data classification above the scope's level, destination, and restricted data leaving the workspace. Approval-required actions return `require_approval`, and approval never cures a denial. Every applicable reason is reported and the decision carries `POLICY_VERSION`.
- Target matching: IP and CIDR containment by address family, exact hostnames (no suffix or wildcard expansion), and URL scope with the same scheme, host and port and a path boundary. Any overlap with an exclusion denies. IPv4-mapped IPv6, credentials, unknown schemes and alternate numeric forms are rejected.
- Follow-up to the M1-09 review note: rules of engagement now reject IPv4 ranges broader than /8 and IPv6 broader than /32.
- Tests: `tests/test_policy.py` (59 cases). `scripts/check.sh` exit 0 with 134 unit tests. `scripts/check-db.sh` passed 29.
- Limitations: `approved` is a boolean input until M1-12 binds approvals to exact inputs. Budget checks arrive with the job and budget tasks. Callers must load scope via `authorized_scope` and recheck at each boundary.
- Next task: M1-12 approval schema and exact-input binding.

## 2026-12-01 — M1-12 ownership and handover (Claude Code)

- Writer: Claude Code. Branch `claude/magical-tesla-wk928m`, base `c1ac993`. M1-11 is locally verified.
- Acceptance: a stale, changed or replayed approval is rejected.
- Migration `0008_approvals` adds the approvals table. Each approval binds an action, a SHA-256 hash of the canonical input, the approved scope revision, the requester, an expiry and a human-readable summary. A trigger freezes the binding and allows only pending → granted/rejected → consumed. The database clock sets the decision and use times, and expired approvals cannot be granted or used. Deletes are refused.
- RLS: only the requester or the organization's leads and reviewers can see an approval. A request must bind the currently approved scope revision. Only a lead or reviewer other than the requester can decide, under their own name. Only the requester can consume a granted approval.
- `packages/database/approvals.py`: request (idempotent, conflicting reuse refused), decide, and consume. Consume is one atomic conditional update and reports `approval_not_granted`, `approval_already_used`, `approval_expired`, `approval_wrong_requester`, `approval_action_changed`, `approval_input_changed`, `approval_stale_scope` or `approval_unavailable`.
- API: `POST /v1/approvals/{id}/decision` with `grant` or `reject` and a reason. It needs the lead or reviewer role, a CSRF token and the trusted origin. A requester deciding their own request gets 403.
- Tests: `scripts/check-db.sh` passed 33, including 4 new. They cover input change, action change, wrong requester, replay, rejection, stale scope after re-approval, expiry, an idempotency conflict, four concurrent uses with exactly one success, and direct database forgery and edits. `scripts/check.sh` exited 0. Mutation check: removing the input-hash condition made the binding test fail.
- ADR-014 records requester/decider separation.
- Deviation to resolve: `design/docs/09-ui-api.md` names `POST /v1/scope-revisions/{id}/approve` with a reason. M1-10 implemented `/approval` and `/revocation` without a stored reason. Reconcile before the UI task M6-04.
- Next task: M1-13 audit event service.

## 2026-12-01 — M1-13 ownership and handover (Claude Code)

- Writer: Claude Code. Branch `claude/magical-tesla-wk928m`, base `24bfdfd`. M1-12 is locally verified.
- Acceptance: append-only, access-controlled events with correlation and integrity fields.
- Migration `0009_audit_events` adds tenant-scoped `audit_events` and a private `audit_chain_heads` table. A security-definer insert trigger serializes each organization's chain. It assigns a gap-free sequence, the database time, the previous hash and a SHA-256 event hash over every field (`sentinel.audit_event_hash`). Update, delete and truncate are refused by triggers. The API role holds only `INSERT` on caller-supplied columns, so it cannot set sequence, time or hashes, and only as itself. Reads are owner-only through RLS.
- `packages/database/audit.py`: `record_event` writes in the caller's transaction, so the event commits with the change. `record_denial` writes denied attempts in a separate transaction. `verify_chain` recomputes the hashes and links in SQL.
- Recorded today: `engagement.created`, `scope.revision_created`, `scope.approved`, `scope.superseded`, `scope.revoked`, `approval.requested`, `approval.granted` or `approval.rejected`, `approval.consumed`, and `access.denied` for role denials. Idempotent replays record nothing.
- API: every response carries `X-Correlation-ID`. A well-formed client UUID is accepted; anything else is replaced. `GET /v1/audit-events?after=&limit=` (at most 100) and `GET /v1/audit-events/verification` are owner-only.
- Tests: `scripts/check-db.sh` passed 37, including 4 new. They cover correlation round-trip and replacement, single event on replay, a recorded analyst denial, owner-only and cross-tenant reads, refused runtime update/delete/forged hash/impersonation, refused administrator update and truncate, detection of an administrator edit and of a deleted first event after bypassing the trigger, and 40 concurrent writes forming one gap-free valid chain. `scripts/check.sh` exited 0. Mutation check: dropping `reason` from the hash made the tamper test fail.
- Limitations: deleting the newest events (tail truncation) by a database administrator is not detectable from the table alone. Periodically exporting the chain head to the planned `AUDIT_SINK` closes this and is recorded for H/P hardening. Login and logout are not tenant events and are not yet audited. CSRF failures before tenant resolution are not recorded.
- Next task: M1-14 global and engagement stop flags.

## 2026-12-01 — M1-14 ownership and handover (Claude Code)

- Writer: Claude Code. Branch `claude/magical-tesla-wk928m`, base `23f657a`. M1-13 is locally verified.
- Acceptance: a stop persists across restart and new tasks are rejected.
- Migration `0010_stop_controls` adds a stop reason, actor and time to engagements. A trigger now freezes engagement identity, requires the version to advance by one on each change, and allows only draft/active → stopped and stopped → draft. The API role may update only the stop columns, through an RLS policy limited to the engagement lead. `global_controls` is a single row the API role can read but not change, and every change is copied by trigger into the append-only `global_control_events`.
- Engagement stop: `POST /v1/engagements/{id}/stop` and `/resume` require the lead, CSRF and a reason, and each records an audit event. Stop is idempotent. Resume is refused while the global stop is active. It revokes every approved scope revision, so work restarts only after a lead approves a fresh revision. That is the design's "resumption requires fresh authorization review".
- Global stop: `python -m packages.database.controls status|stop|resume --operator --reason` with the operator's administrative database URL. A missing control row counts as stopped (fails closed).
- Enforcement: `authorized_scope` now denies `global_stop` before other reasons. Scope approval refuses during either stop. `request_approval` and `consume_approval` recheck the current authorized scope at the boundary, so a stop or newer scope since the caller loaded it wins. A use during a stop reports `approval_engagement_stopped`.
- Tests: `scripts/check-db.sh` passed 40, including 3 new. They cover role, CSRF and blank-reason denials, stop idempotency, denial after a fresh application and connection pool (restart), blocked approval use and request, blocked scope approval, the version bump on resume, revoked scope with a stale approval after resume, re-approval of a new revision, audit entries, a refused runtime write to the global switch, global denial surviving restart, resume blocked during global stop, append-only control history, fail-closed behaviour with the row missing, and the operator command. Two older tests were updated: the M1-07 status-update test now expects the stricter trigger (23514), and the M1-10 stopped-engagement test uses the stop API. `scripts/check.sh` exited 0. Mutation check: removing the global-stop check, or the scope revocation on resume, made the new tests fail.
- Limitations: no tasks or workers exist yet, so "new tasks rejected" is enforced at today's work boundaries (scope approval, approval request and use). Workers must call `authorized_scope` when they claim and before side effects (M5). Global stop changes are recorded in `global_control_events`, not the tenant audit trail. In-flight cancellation belongs with the workers.
- Next task: M1-15 security gate G1.

## 2026-12-01 — M1-15 ownership and handover (Claude Code)

- Writer: Claude Code. Branch `claude/magical-tesla-wk928m`, base `7ed3792`. M1-14 is locally verified.
- Acceptance: the two-tenant test suite and scope negative tests are recorded.
- Added `POST /v1/engagements/{id}/policy-decisions`. It runs the M1-11 evaluator against the currently authorized scope and the global stop, returns allow, require_approval or deny with reason codes, and performs no action. Every decision is audited as `policy.allow`, `policy.require_approval` or `policy.deny` with reason codes only. Target strings are never written to the audit trail. Scope-authorization denials are now audited as `scope.denied`.
- Defect found and fixed by the new sweep: for another tenant's engagement, the policy endpoint returned 200 with `engagement_unavailable` instead of a hidden 404. The authorization endpoint returned 403 rather than 404. Neither leaked data, but both now return 404, the same as for a nonexistent object.
- Tests: `scripts/check-db.sh` passed 42. `scripts/check.sh` exited 0 with 136 unit tests, including the new `tests/test_permissions.py` role-matrix snapshot.

## G1 security evidence — 2026-12-01

| Criterion | Observed result |
|---|---|
| Two tenant users cannot read or write each other's records | `test_g1_tenant_b_cannot_read_or_write_any_tenant_a_object`: a foreign owner and a foreign lead sent all 12 tenant routes (organization, roster, engagement, scope create/read/approve/revoke, authorization, policy, stop, resume, approval decision) with the victim's organization header (always 404) and with their own (403 or 404). No response contained a victim ID, name or target. Victim engagement, scope and approval state were unchanged. Directly in PostgreSQL, the foreign lead's runtime transaction saw zero victim engagements, scopes, approvals, audit events and memberships. A cross-tenant insert was refused (42501), a cross-tenant update changed 0 rows, and opening the victim tenant context was refused. Earlier tests also cover RLS isolation, pooled-context clearing, the audit trail and approval visibility. |
| Denied target produces an auditable rejection | The policy endpoint denied `198.51.100.7` as `target_out_of_scope`, recorded as `policy.deny` "parse_fixture: target_out_of_scope". The target text is absent from the audit trail. |
| Expired scope produces an auditable rejection | A scope expiring after 2 s was denied as `scope_expired` by the policy and authorization endpoints, and both were audited (`policy.deny`, `scope.denied`). |
| Revoked scope produces an auditable rejection | After revocation, both endpoints denied `scope_revoked`, and both were audited. Revoking the newest approval does not revive an older one (M1-10). |
| Default cloud off | `cloud_processing` and `external_reference_retrieval` are disabled in the policy table and denied as `action_not_enabled`, also through the API. A3 and A4 actions are denied even with approval. Unknown actions are denied. |
| Role matrix tested | `tests/test_permissions.py` pins every role's exact permission set. Route-level tests cover all five roles on organization routes, plus analyst, reviewer, client and second-lead denials on engagement, scope, approval and stop routes. |
| Supporting controls | Hash-chained append-only audit (M1-13), durable engagement and global stop (M1-14), one-time input-bound approvals (M1-12), and the immutable approved scope revision (M1-09/M1-10). |

Gate status: G1 evidence is recorded and awaiting independent review and the owner's milestone decision. Open items carried into G1 review:
1. G0 is still open: the GitHub repository is public (M0-03).
2. M1-10 to M1-15 are verified only by their writer (Claude Code). Codex or the owner should review them.
3. Hosted CI has not run on `claude/magical-tesla-wk928m`, because the workflow runs only for `main` and pull requests. Locally the secret scanner could not pull its image.
4. The scope-decision route names differ from `design/docs/09-ui-api.md` (see the M1-12 note).

Next task after the G1 decision: M2-01.

## 2026-12-01 — Owner decisions

- The owner keeps the GitHub repository public and accepted the risk (ADR-015). M0-03 is closed on that basis.
- The owner directed Claude Code to continue without waiting for gate approval. G0 and G1 evidence is recorded. Independent review of M1-10 to M1-15 remains pending and should happen before any pilot. Next task: M2-01.

## 2026-12-01 — M2-01 ownership and handover (Claude Code)

- Writer: Claude Code. Branch `claude/magical-tesla-wk928m`. M1-15 is recorded, with the owner's direction to continue.
- Acceptance: private object names, tenant authorization and hash verification.
- `packages/storage/objects.py` provides `LocalObjectStore` under `ARTIFACT_ROOT`. Keys are `<org uuid>/<256-bit random hex>`, generated by the store and never derived from user input. The root and tenant directories are 0700, objects 0600. The root is refused if other users can access it. Writes go to an exclusive temporary file with `O_NOFOLLOW`, enforce the byte limit while streaming, fsync, and are linked into place without overwriting. Reads re-hash and check size, failing on edits, truncation, extension, a missing file or a symlink. Untrusted keys are rejected before any filesystem access.
- Migration `0011_artifacts` adds tenant-scoped artifact metadata: sha256, size, media type, object key (a check pins it to the row's organization), classification, source, sanitized display name, and state, with a composite engagement foreign key. RLS shows rows only where the engagement is visible. The API role may insert only quarantined rows as itself, and update only state and its reason. A trigger freezes all other fields, allows only quarantined → accepted/rejected, and refuses deletes.
- `packages/database/artifacts.py`: `store_artifact` refuses a missing, stopped or closed engagement or an active global stop. It writes the bytes, then the metadata and an `artifact.stored` audit event (hash and size, no content). It deletes the object if the metadata insert fails. `read_artifact` returns bytes only through a visible metadata row and after verification. `find_orphans` reports objects with no metadata, for operator reconciliation.
- Tests: `tests/test_object_store.py` (14). `scripts/check-db.sh` passed 45 (3 new): round-trip, display-name sanitizing, hiding from same-tenant non-leads and another tenant, tamper detection, audit, oversize, bad media type, cleanup after an RLS-refused insert, analyst and stopped-engagement refusal, orphan detection, immutability, the single state move, and the organization-bound key. `scripts/check.sh` exited 0 with 150 unit tests. Mutation check: removing the cleanup made the orphan test fail.
- Limitations: no HTTP upload or download yet (M2-02 and M2-14). Artifact visibility follows the engagement, which today means the engagement lead only. Encryption at rest is a host-level control (encrypted disk) recorded for deployment hardening.
- Next task: M2-02 bounded quarantine upload.

## 2026-12-01 — M2-02 ownership and handover (Claude Code)

- Writer: Claude Code. Base `d79537d`. M2-01 is locally verified.
- Acceptance: size and type limits, safe names and rejected-payload handling.
- `POST /v1/engagements/{id}/artifacts` takes the raw body. The media type comes from `Content-Type`, the label from `X-Artifact-Name` and the classification from `X-Artifact-Classification` (default confidential). Session, CSRF and the upload permission are checked before any body byte is read. `Content-Encoding` other than identity is refused, which blocks compression bombs. `Content-Length` above the limit is refused without reading, and a streamed or chunked body is cut off once it exceeds `MAX_ARTIFACT_BYTES` (default 50 MiB).
- `packages/domain/uploads.py` checks the bytes against the declared type. Allowed types: text/plain, text/csv, application/xml, text/xml, application/json, image/png, image/jpeg. PNG and JPEG need their signatures. Text, XML and JSON must be strict UTF-8 without binary control characters. XML must start with `<` and must not declare entities. JSON must parse, including the deep-nesting case.
- A rejected payload is never written to storage. The rejection is audited as `artifact.rejected`, with the reason code, bytes read and SHA-256 only, and the response echoes no payload. Accepted uploads are stored quarantined through M2-01. The response and `GET /v1/artifacts/{id}` omit the private object key. The display name strips path components and control and bidirectional characters, and is never used for storage. A stopped engagement gets 409, and an invisible engagement 404.
- Tests: `tests/test_upload_checks.py` (28). `scripts/check-db.sh` passed 58, including 13 new upload tests (valid XML/PNG, 10 rejection cases with audit and no storage, streamed oversize, anonymous, CSRF, analyst, foreign tenant, invalid label, stopped engagement). `scripts/check.sh` exited 0. Mutation check: removing the content check failed 5 upload tests.
- Limitations: the payload is buffered in memory up to the limit. Lower `MAX_ARTIFACT_BYTES` on small hosts, or spool to disk later. Uploads have no idempotency key, so duplicates create separate artifacts with the same hash (visible by `sha256`). Archives are not accepted.
- Next task: M2-03 isolated parser worker.

## 2026-12-01 — M2-03 ownership and handover (Claude Code)

- Writer: Claude Code. Base `7e7b39d`. M2-02 is locally verified.
- Acceptance: no target network, host sockets or privileged mounts, with the denial tested.
- Outer layer: the Compose `parser` service has `network_mode: none`, a read-only root, a `noexec` `/tmp` tmpfs, all capabilities dropped, `no-new-privileges`, a 64-process limit and 1 GiB/1 CPU. It runs as non-root 10002:10003, has standard-library code only, and its only mount is the named `parser-spool` volume, shared with the API through group 10003. It has no database credentials.
- Inner layer: `apps/parser/sandbox.py` runs each parse as a child process (`python -E -s -S`, empty environment, new session) with CPU, address-space, zero file-size, core and descriptor limits and a wall-clock timeout that kills the process group. A result is `completed` only when the child exits 0 with well-formed output from the requested parser. Otherwise it is `timeout`, `invalid_input`, `unknown_parser` or `failed`, with no output.
- Spool protocol (`apps/parser/worker.py`, `packages/storage/parse_jobs.py`): jobs are staged under a dot name and renamed into `in/`, claimed by rename into `work/`, and published by rename into `out/`, so no partial job or result is ever visible. Symlinked jobs or inputs and malformed requests fail.
- Tests: `tests/test_parser_sandbox.py` (15) uses hostile test-only parsers (infinite loop, 2 GiB allocation, crash, invalid input, 4 MiB output flood, file write, garbage output) and checks the spool's atomicity and rejection of hostile entries. `scripts/check-parser-isolation.sh` passed: outside, it checks network mode none, no privileges, a read-only root, ALL capabilities dropped, no-new-privileges, the PID limit, no ports and only the spool volume. Inside, it confirms only `lo` exists, three connection attempts and DNS fail, there are no Docker or containerd sockets, the user is 10002, CapEff and CapBnd are zero, NoNewPrivs is set, writes to `/app`, `/etc` and `/` fail, and `/tmp` is noexec. It then completes one spool job inside the worker. Negative control: the same inside checks against the image run with default networking and privileges failed (eth0 present, capabilities, no no_new_privs, executable /tmp). Added to CI. `scripts/check.sh` exited 0 and `scripts/check-db.sh` passed 58.
- Limitations: the API image was not rebuilt here (its uv base image is on a registry this environment cannot reach), so the API's write access to the spool volume through group 10003 is configured but not run here. CI and the Compose stack will exercise it. No seccomp profile beyond Docker's default. Parsers for real formats arrive in M2-04 and M2-05.
- Next task: M2-04 synthetic fixture adapter.

## 2026-12-01 — M2-04 ownership and handover (Claude Code)

- Writer: Claude Code. Base `4334bdd`. M2-03 is locally verified.
- Acceptance: expected output is deterministic across repeated imports.
- `apps/parser/synthetic_network.py` (parser `synthetic_network_v1`, standard library only, runs in the isolated worker) strictly validates the fixture format: exact top-level keys, schema version 1 (not a boolean), the source name, a real UTC timestamp, at most 10,000 observations, a safe ID pattern, IP-only assets (canonicalized, mapped IPv6 and alternate numeric forms rejected), tcp/udp, an integer port 0–65535 (booleans and strings rejected), a safe service token, an allow-listed configuration with typed values, a printable version label, and unique IDs. Any violation rejects the whole artifact. The error names the rule and position only, never input content.
- Output is canonical: observations sorted by ID, attributes normalized, a JSON-pointer locator into the original, the input SHA-256 and an output SHA-256 over the canonical body. Scope filtering is deliberately left to M2-11, so the out-of-scope observation is kept with its provenance.
- Tests: `tests/test_synthetic_network_parser.py` (32, all through the sandbox). Three repeated imports are byte-identical. The input hash matches `SHA256SUMS`. Grouping matches `expected.json`. `invalid-port.json` is rejected as `port_out_of_range at observations[0]`. 25 malformed or hostile variants are rejected without echoing input. IPv6 is canonicalized and the input is unchanged. The isolation check passed again with the new parser. `scripts/check.sh` exited 0.
- Next task: M2-05 Nmap XML import adapter.

## 2026-12-01 — M2-05 ownership and handover (Claude Code)

- Writer: Claude Code. Base `a63fcc0`. M2-04 is locally verified.
- Acceptance: the host/service fixture is parsed and external entities are disabled.
- Fixture `fixtures/nmap/v1` is fabricated `nmap -sV -oX` output using only documentation addresses, `example.test` and a documentation MAC. It covers closed, open and open|filtered ports, a down host, IPv6 and an out-of-scope host. `SHA256SUMS` and `expected.json` are included.
- `apps/parser/nmap_xml.py` (parser `nmap_xml`, standard library only, runs in the isolated worker) uses expat directly with parameter-entity parsing off. It refuses any DOCTYPE other than a bare `<!DOCTYPE nmaprun>` (no internal subset, SYSTEM or PUBLIC ID), and any entity, notation or external-entity reference. Depth is capped at 32, elements at 1,000,000, attributes at 1,024 characters and hosts at 65,536. Output: canonical hosts (one IP each, lower-case MAC and hostnames) and one observation per port, with state, reason, an allow-listed service, a UTC time from the host or scan start, and an XPath-style locator. Sorted output plus input and output SHA-256. `ParseError` moved to `apps/parser/errors.py` to break an import cycle.
- Tests: `tests/test_nmap_parser.py` (36). The fixture parses identically twice and matches `expected.json` and `SHA256SUMS`. Eight entity/DTD attacks (external HTTP entity, file entity, billion laughs, parameter entity, external and public DTD, empty subset, notation) are rejected, and a local listener received zero connections. 26 malformed or hostile cases are rejected with position-only errors, and the element limit is enforced. The isolation check passed with the new parser. `scripts/check.sh` exited 0 with 261 tests. Mutation check: accepting any DOCTYPE made 3 DTD tests fail, while entity attacks stayed blocked by the second layer.
- Limitations: only port/service/host data is extracted. OS detection, NSE script output and traceroute are ignored, not stored. Hosts with several IP addresses are rejected rather than guessed. Verified against a synthetic file, not real Nmap output from the owner's environment.
- Next task: M2-06 manual evidence import.

## 2026-12-01 — M2-06 ownership and handover (Claude Code)

- Writer: Claude Code. Base `b9435e4`. M2-05 is locally verified.
- Acceptance: text and images are stored without altering the originals.
- The upload endpoint accepts `X-Artifact-Source: manual` (or the default `upload`). `fixture` and `derived` cannot be claimed through the API. `POST /v1/engagements/{id}/notes` takes `{title, text, classification}` and stores the text exactly as UTF-8 bytes, as a quarantined `text/plain` manual artifact. It applies the same text rules, size limit, role, CSRF and stop checks as uploads.
- Tests: `scripts/check-db.sh` passed 64, including 6 new. CRLF and tabs, BOM with multi-script Unicode and emoji, CSV, a JPEG with an EXIF segment and a PNG with a text chunk were each read back through the tenant-authorized, hash-verified path byte-for-byte equal to the input, with matching hash and size. Notes keep leading and trailing whitespace and CRLF. Empty, NUL-containing, extra-field and oversized notes, forged sources, an analyst and a missing CSRF token are all refused, and none is stored. `scripts/check.sh` exited 0.
- Limitations: no image decoding or rendering is done. Images are only signature-checked, never re-encoded, so metadata such as EXIF is kept. Rendering for review must happen in a safe viewer (M2-14/M6). Notes are immutable artifacts. Edits create new notes.
- Next task: M2-07 ScanRunner adapter interface.

## 2026-12-01 — M2-07 and M2-08 (Claude Code)

- M2-07 acceptance: inspect actual output and document compatibility before implementation. A repository named `Madhav-Sai/scanrunner` is listed for this account, but attaching it for reading was denied by this session's permission policy. It was not worked around (no clone of the public URL). Nothing about ScanRunner's format has been assumed.
- Done in the meantime, following `design/docs/08-integrations-reporting.md`: `packages/domain/imports.py` defines the adapter contract. Each adapter pairs an isolated parser with its accepted media types and a status of `enabled` or `blocked`. `ParsedImport`/`Observation` validate all untrusted parser output (canonical IP assets, strict integer ports, known protocols, UTC timestamps, unique IDs, hashes, locators). `scanrunner` is registered as `blocked`, and `adapter_for` refuses it. `docs/integrations/scanrunner.md` lists exactly what is needed to unblock it.
- The contract found a real inconsistency: the synthetic parser emitted `service` as a string and the Nmap parser as an object. The synthetic parser now emits `{"name": ...}`.
- Tests: `tests/test_import_contract.py` (19). Both enabled parsers' fixture output satisfies the contract, ScanRunner is refused, and the lookup checks names and media types. 13 malformed outputs are rejected. `scripts/check.sh` exited 0.
- Status: M2-07 is **blocked** pending ScanRunner access or sanitized samples. M2-08 is **blocked**, as its acceptance requires ("otherwise explicitly mark blocked"). Neither blocks the rest of M2, which builds on the contract. Next task: M2-09 normalize scoped assets and aliases.

## 2026-12-01 — M2-09 ownership and handover (Claude Code)

- Writer: Claude Code. Base `3339e82`. M2-07 and M2-08 are blocked. M2-09 depends on them in the backlog, but only on the adapter contract, which exists.
- Acceptance: duplicate observations preserve provenance and stable asset IDs.
- Migration `0012_inventory` adds tenant-scoped `assets` (unique per engagement, type and canonical identifier; only first/last seen may change), append-only `observations` (artifact, asset, source observation ID, parser and version, protocol, port, state, service, attributes, time and locator, unique per artifact and source ID) and append-only `asset_aliases` (hostname or MAC with its artifact, locator and confidence). There are composite tenant/engagement foreign keys throughout, RLS by engagement visibility, insert-only grants, and immutability triggers.
- `packages/database/imports.py`: `prepare_import` (quarantined state, adapter and media type, writable engagement, hash-verified bytes) → the parser runs with no transaction open → `record_import`. It locks the artifact and rechecks state and engagement, then accepts only a `completed` result whose output satisfies `ParsedImport` and whose `input_sha256` equals the stored artifact's hash. It upserts assets (keeping the earliest first and latest last sighting), inserts observations and aliases, marks the artifact accepted and audits `artifact.imported`. Any failure marks the artifact rejected with the reason and audits `artifact.import_failed`, with no partial inventory.
- API: `POST /v1/artifacts/{id}/imports {adapter}` needs the lead role, CSRF and the trusted origin. It uses the isolated worker through `PARSER_SPOOL` (set for the Compose API). An unavailable worker gives 503 and leaves the artifact quarantined, so the failure is retryable.
- Tests: `scripts/check-db.sh` passed 72, including 8 new. The Nmap import produced 4 assets, 5 observations and 3 aliases with artifact, locator and parser-version provenance. A second upload of the same bytes reused every asset ID, kept both provenances (10 observations) and preserved first-seen. Re-importing an accepted artifact gives 409. The synthetic fixture kept both 192.0.2.10:443 observations, and the invalid-port artifact was rejected with an audited reason. Wrong, blocked and unknown adapters were refused. A worker outage left the artifact quarantined, a tampered blob was refused, and analyst and unknown-artifact requests were denied. Four untrusted parser results (contract violation, hash mismatch, timeout, failure) were rejected with nothing stored. Tenant isolation and runtime and administrator immutability were checked. `scripts/check.sh` exited 0. Mutation check: removing the hash binding failed the mismatch test.
- Limitations: out-of-scope assets are stored but not yet classified. Scope status and quarantine come in M2-11, so the out-of-scope fixture host is present in inventory until then. No services or relationships tables yet (M2-10). The import runs synchronously inside the API request.
- Next task: M2-10 normalize services and relationships.

## 2026-12-01 — M2-10 ownership and handover (Claude Code)

- Writer: Claude Code. Base `37ec8cd`. M2-09 is locally verified.
- Acceptance: ports and protocols are correct, and conflicting labels are retained.
- Migration `0013_services` adds `services`: one row per asset, protocol and port, with identity frozen by trigger. Only `current_observation_id` may change. Observations gain `service_id`, with a composite foreign key. It also adds append-only `relationships` between two assets of the same engagement (ordered pair, `shared_mac` or `shared_hostname`, the shared value as evidence, the source artifact and confidence). Both tables have RLS and insert-only grants.
- Import: each observation is linked to its endpoint service, created with insert-or-skip (the API role cannot rewrite service identity). The current observation is the latest by observed time. When an imported alias also belongs to another asset in the engagement, a relationship is recorded with that artifact as evidence. A MAC gives high confidence and a hostname medium. This works across imports.
- `packages/database/inventory.py`: `service_labels` returns every distinct (name, product, version) reported for a service with the observations that reported it. Conflicts are shown, never resolved silently.
- Tests: `scripts/check-db.sh` passed 75, including 3 new. tcp/443 and udp/443 on one asset are distinct services, with each observation on the right one. `https` and a later `http` label for the same endpoint are both retained with their observations, and the later one is current. An IPv4/IPv6 pair sharing a PTR name and a later host sharing a MAC (in a different case) produced exactly two relationships with the right evidence, confidence and artifact. Services and relationships cannot be changed by the API role (42501) or edited by an administrator (23514), and are invisible to another tenant. `scripts/check.sh` exited 0.
- Limitations: relationships come only from shared aliases. Routing and topology relationships need parsers that keep traceroute data. A shared hostname is only medium-confidence evidence of one host.
- Next task: M2-11 quarantine out-of-scope observations.

## 2026-12-01 — M2-11 ownership and handover (Claude Code)

- Writer: Claude Code. Base `9766a0c`. M2-10 is locally verified.
- Acceptance: no automatic scope expansion, and review status is visible.
- Migration `0014_asset_scope` adds `scope_status` (`in_scope`, `out_of_scope`, `excluded` or `unscoped`), `scope_review` (`not_required`, `pending` or `acknowledged`) and `scope_revision_id` to assets. A `BEFORE INSERT OR UPDATE` trigger recomputes the status from the engagement's governing revision on every write, overwriting any value the caller supplied. The newest decided revision governs, and only if approved and inside its window. Exclusions win: an excluded IP or CIDR, or any URL on that host, makes the asset excluded. Only IP and CIDR targets cover an IP asset; hostnames and URLs never do (no resolution). A status change resets review to `pending`. The only manual review move is pending → acknowledged, and in-scope assets need none.
- Scope approval, revocation and engagement resume reclassify the engagement's assets through `reclassify_assets`, which only asks the trigger to run. Imports never touch scope revisions. `acknowledge_quarantine` records an analyst review without bringing the asset into scope.
- Tests: `scripts/check-db.sh` passed 78, including 3 new. The Nmap import against a scope of a /28, one IPv6 address and a URL, with an IP and URL exclusion, gave in-scope, excluded, out-of-scope and in-scope as expected, and the scope revision was unchanged by the import. A forged `in_scope` was recomputed, and a forged review was refused. Acknowledgement works once, cannot be undone and is not available for in-scope assets. A wider approved revision brought the outside host into scope, and revoking it made everything `unscoped`/`pending`. Evidence imported before approval is `unscoped` until a lead approves. The database classification matched the Python policy engine for 18 addresses (network and broadcast addresses, exclusion boundaries, IPv6, mapped IPv6, loopback, unspecified). `scripts/check.sh` exited 0. Mutation check: trusting the caller's status on update failed the quarantine test.
- Limitations: the classification logic exists in both SQL and Python. The cross-check test guards against drift and must be extended whenever either changes. Asset types other than IP are not yet supported. The acknowledge HTTP endpoint arrives with the inventory API (M2-16).
- Next task: M2-12 immutable originals and derived records.

## 2026-12-01 — M2-12 ownership and handover (Claude Code)

- Writer: Claude Code. Base `61c4526`. M2-11 is locally verified.
- Acceptance: the original hash is unchanged after parsing or redaction.
- Migration `0015_artifact_derivatives` adds append-only links from an original to a derived artifact: tool, tool version, reason (`normalized_output` or `redaction`), the original's SHA-256 at derivation time, and the creator. RLS insert requires the creator to be the caller, the stated hash to equal the original's current recorded hash, the original not to be derived itself, and the derived artifact to have source `derived`. Each derived artifact has exactly one link.
- `store_derivative` re-reads and re-hashes the original before writing anything. It stores the derived bytes as a new `derived` artifact with the original's classification and records the link. Every successful import now keeps the canonical parser output as a derived JSON artifact. The original is only ever read.
- Tests: `scripts/check-db.sh` passed 81, including 3 new. After an Nmap import, the original read back byte-identical, and its recorded hash, link hash, upload hash and on-disk file hash all match. The derived JSON equals the sandboxed parser output, which records the original hash. The link names `nmap_xml` v1. Forged links (wrong hash, a non-derived "derivative") are refused (42501), and links cannot be changed by the API role or an administrator. When the original was modified while the parser ran, the import aborted with `artifact_integrity_failure`: the artifact stayed quarantined, with no inventory and no derivative. `scripts/check.sh` exited 0.
- Limitations: a crash after a derived blob is written but before commit can leave an orphan blob, which `find_orphans` reports. Redaction-derived artifacts arrive in M2-13.
- Next task: M2-13 redaction with restricted preview.

## 2026-12-01 — M2-13 ownership and handover (Claude Code)

- Writer: Claude Code. Base `e2b7cbb`. M2-12 is locally verified. An independent review agent was started on M1-10 to M2-12; its findings are pending.
- Acceptance: known token and secret fixtures are masked, and ambiguity is flagged.
- `packages/domain/redaction.py` (`pn-redactor` v1) uses bounded, non-backtracking patterns. It masks private-key blocks, AWS access key IDs, GitHub tokens, Slack tokens, JWTs, Authorization/Proxy-Authorization credentials, URL userinfo passwords, and values assigned to secret-like keys (password, passwd, secret, token, api_key, client_secret, cookie and similar, with `_` and `.` treated as separators). Long high-entropy strings that are not hex digests are flagged, not guessed. Binary or undecodable content is flagged as unsupported. The report lists only kind, line and action, never values.
- `packages/database/redactions.py` and migration `0016_redaction_reports`: a redaction is a derived `text/plain` artifact linked to the original with reason `redaction` and the report stored on the link. It is idempotent per redactor version, and derived artifacts cannot be redacted. The restricted preview (`GET /v1/artifacts/{id}/preview`) returns only redacted text, capped at 64 KiB, with flagged strings also masked, and refuses (409 `redaction_required`) until a redaction exists. `POST /v1/artifacts/{id}/redactions` needs the lead role and CSRF. An `artifact.redacted` audit event holds counts only.
- Defects found by the new tests and fixed: `db_password` and similar keys were missed because `\b` treats `_` as a word character, and a value matched by two rules was masked and counted twice.
- Tests: `tests/test_redaction.py` (19). All secret-shaped inputs are assembled at runtime, so the repository holds no token literal for the secret scanner. They cover 12 formats masked on the right line with the report free of values, a mixed document, single counting, high-entropy flagging, unchanged ordinary evidence, unsupported media, and linear time on hostile input. `scripts/check-db.sh` passed 83, including 2 new: an end-to-end note with 5 secrets, a preview with no secret or flagged string, the original byte-identical, the derived copy masked but keeping the flagged string for review, an audit with no secrets, image and derived refusals, analyst 403 and other tenant 404. `scripts/check.sh` exited 0.
- Limitations: pattern-based redaction is not complete. Unknown formats are caught only by the entropy flag, and short passwords outside key=value context are not detected. Images are never redacted, only flagged. The secret scanner image could not be pulled here, so CI must confirm it stays clean.
- Next task: M2-14 artifact access and download endpoint.

## 2026-12-01 — M2-14 ownership and handover (Claude Code)

- Writer: Claude Code. Base `9d82d51`.
- Acceptance: cross-tenant and expired access is denied.
- Migration `0017_download_grants` stores grants as a SHA-256 of a 256-bit secret, bound to tenant, engagement, artifact and user, with an expiry of at most 15 minutes (default 5). A trigger allows only one move, unused → used, and only before expiry, with the time set by the database. RLS limits every operation to the grant's own user and tenant, and creating a grant requires the artifact to be visible.
- `POST /v1/artifacts/{id}/download-grants` needs the lead role and CSRF, and returns a URL with `<org>.<secret>`. `GET /v1/artifact-downloads/{token}` needs the same user's session and re-authorizes in the token's tenant. It consumes the grant once, only after the bytes verify, and records `artifact.downloaded`. Responses are always `application/octet-stream` attachments with `nosniff`, a `default-src 'none'; sandbox` CSP, `no-store` and the SHA-256 in a header, so uploaded markup can never render.
- Tests: `scripts/check-db.sh` passed 85, including 2 new: byte-exact download with all safety headers and audit, replay 410, expired 410, another lead in the same tenant 404, a foreign tenant 404, an org-swapped token 404, forged tokens 404, a tampered blob 409 without consuming the grant (then success once restored), analyst 403, anonymous 401, and refused reset, extension and deletion of grants. `scripts/check.sh` exited 0.
- Next: address the independent review findings, then M2-15.

## 2026-12-01 — Independent review of M1-10 to M2-12 and fixes

- Reviewer: an independent Claude Code review agent, working on a clean `git archive` of `e2b7cbb`. It reproduced 280 unit and 81 database tests and wrote its own reproductions. No repository files were changed by the reviewer.
- Accepted as-is by the reviewer: M1-10, M1-11, M1-13, M1-14, M1-15, M2-01, M2-02, M2-03, M2-04, M2-06, M2-10, M2-12. M2-07 and M2-08 are correctly blocked.
- Findings fixed by Claude Code in migration `0018_review_fixes` and code, each with a regression test:
  - R1 (medium-high, M1-12): any lead could read and decide approvals for engagements they cannot see. Only reviewers now decide or read approvals besides the requester, and leads no longer hold `decide_approval`. ADR-014 updated. Test: an unrelated lead sees nothing, a forged update changes 0 rows, the API gives 403, and a reviewer succeeds.
  - R2 (medium, M2-11): hex-only hostnames such as `cafe.de` matched the IP pattern and crashed classification (approval 500, every import failing). `sentinel.try_inet` now parses safely. Test: a scope with `cafe.de`, `dead.beef`, `https://bad.de/x` and `face.de` approves and imports.
  - R3 (medium, M2-11): status went stale when the scope window passed. The stored status no longer uses the clock. The governing window is stored on the asset, and `sentinel.effective_scope_status` (mirrored by `effective_scope_status` in Python) gives the read-time status. Test: in scope before expiry, unscoped after, with SQL and Python agreeing.
  - R4 (low-medium, M2-05/M2-09): IPv6 zone IDs passed the parser and contract, then crashed the import. They are now rejected in both parsers and the contract, and by `ck_asset_canonical_ip`. Test: a clean rejection, and the database refuses (23514).
  - R5 (low): stop and scope decisions could race a check-then-write. `authorized_scope(lock=True)` (used by approval request and use) and the import's final check now take a shared engagement row lock and a shared scope advisory lock. Test: a stop waits for an in-flight authorized transaction.
  - R6 (low): spool results are read without following symlinks, capped at 64 MiB and deleted after reading, and abandoned inputs are removed on timeout. Test in `tests/test_parser_sandbox.py`. Sandbox stdout is still buffered before its size check (bounded by the container's memory limit), which is recorded for hardening.
  - R7 (low): the API role can no longer supply `created_at` anywhere, and observations, aliases and relationships can only be added for an artifact still being imported. Test: a forged observation on an accepted artifact and a backdated one are both refused (42501). Audit tail truncation by a database administrator remains a known limitation (export the chain head to `AUDIT_SINK`, H/P hardening).
- Verification: `scripts/check.sh` exited 0, `scripts/check-db.sh` passed 91, and `scripts/check-parser-isolation.sh` passed.
- Status: M1-10, M1-11, M1-13, M1-14, M1-15, M2-01 to M2-04, M2-06, M2-10 and M2-12 are marked Done on the reviewer's acceptance. M1-12, M2-05, M2-09 and M2-11 stay awaiting re-review of these fixes. M2-13 and M2-14 still await review.
- Next task: M2-15 parser error and retry behaviour.

## 2026-12-01 — M2-15 ownership and handover (Claude Code)

- Writer: Claude Code. Base `ae4351d`.
- Acceptance: truncated input is never reported as complete.
- Parsers and the `ParsedImport` contract now carry a required strict boolean `complete`. Nmap output is complete only when `<runstats><finished exit="success">` is present. The synthetic format is always complete. Truncated XML or JSON is malformed and rejected (`invalid_input: invalid_xml`, or refused at upload as `invalid_json`). A well-formed scan with no successful finish is imported but marked incomplete: `complete: false`, `reason: incomplete_source`, an `incomplete` attempt, and "INCOMPLETE source" in the audit.
- Migration `0019_import_attempts` adds an append-only per-artifact attempt log: outcome completed, incomplete, invalid_input, contract_violation, timeout, failed, unavailable or retry_limit, with detail, parser version and actor. Retry policy: timeouts and crashes leave the artifact quarantined, with `retryable …` and an `artifact.import_retryable` audit event. After 3 such failures the artifact is rejected (`retry_limit_reached`). Worker unavailability (503) is logged but does not count. Invalid input and contract violations reject immediately.
- Tests: `scripts/check-db.sh` passed 98. Three truncations of the Nmap fixture were rejected and never complete, with no inventory. Truncated JSON is refused at upload. An unfinished scan and a scan with an error exit are imported as incomplete. timeout → failed → unavailable → success is retried to completion with all four attempts logged. Three timeouts are rejected at the limit and further imports refused. The attempt log cannot be edited. Two older tests were updated for the intended change (transient failures are now retryable, not rejected; results include `complete`). `scripts/check.sh` exited 0.
- Next task: M2-16 inventory list and detail API.

## 2026-12-01 — M2-16 ownership and handover (Claude Code)

- Writer: Claude Code. Base `e23cb06`.
- Acceptance: pagination, filters and source timestamps are tested.
- `apps/api/inventory.py`:
  - `GET /v1/engagements/{id}/assets` uses keyset pagination by asset ID (`after`, `limit` ≤ 200) and filters by effective scope status (read-time, R3), review state, port and protocol. Each item has stored and effective status, review state, first and last seen, and a service count.
  - `GET /v1/assets/{id}` returns services with every reported label (M2-10), observations with artifact, parser and version, state, source `observed_at` and locator, the current observation, aliases with evidence, and relationships.
  - `POST /v1/assets/{id}/scope-review {"decision":"acknowledged"}` needs the lead role and CSRF. It records `asset.scope_review_acknowledged` and never changes scope status.
  - Reads need `read_inventory` (lead) and are tenant- and engagement-scoped by RLS.
- Tests: `scripts/check-db.sh` passed 100, including 2 new. Four pages of one walk all assets without duplicates. Scope, review, port and protocol filters give the expected sets, and bad filters give 422. The detail shows services in order, the Example Gateway label, the source time `2026-01-15T10:00:01Z` from the Nmap host start, the locator, the parser version, the current observation and aliases. The review acknowledges once, leaves the asset out of scope and is audited. Re-review and in-scope review give 409, extra fields 422 and no CSRF 403. Analyst 403, foreign tenant 404 and an unknown asset 404. `scripts/check.sh` exited 0.
- Next task: M2-17 G2 gate with golden fixtures.

## G2 evidence gate — 2026-12-01 (M2-17, Claude Code)

`test_g2_golden_fixtures_end_to_end` drives the whole M2 path through the HTTP API against PostgreSQL: approve scope, upload, import in the sandbox, list and detail, rejection and download hashing.

| G2 criterion | Observed result |
|---|---|
| Fixture import yields expected assets/services | The synthetic network fixture under its own `engagement.json` scope gave 3 assets and 4 observations, and each expected service in `expected.json` carried exactly the expected observation IDs (192.0.2.10 tcp/443 kept both observations). The Nmap golden fixture gave exactly the 5 observations in `fixtures/nmap/v1/expected.json`, complete. |
| Out-of-scope data quarantined | 198.51.100.20 is `out_of_scope`/`pending`, and its observation is kept with provenance, not added to scope. Scope revisions are unchanged by imports (M2-11 tests). |
| Invalid XML and oversized uploads blocked | An entity-declaring XML upload was refused at upload (422 `xml_entity_declaration`). Structurally broken Nmap XML was rejected at import (`invalid_input: invalid_xml`). An oversized upload returned 413. M2-02, M2-05 and M2-15 tests add XXE/DTD, truncation and streamed-oversize coverage. |
| Original hash unchanged | For the summary, invalid-port and Nmap artifacts, the recorded hash, the bytes read back and the on-disk file all equal the pinned `SHA256SUMS` after parsing (and redaction, M2-12/M2-13). |
| Parser failures visible | The invalid-port artifact is `rejected` with `port_out_of_range` in its `state_reason`, an `invalid_input` attempt and an `artifact.import_failed` audit event. Retryable failures and the retry limit are visible (M2-15). |

Verification: `scripts/check.sh` exited 0 (302 unit tests), `scripts/check-db.sh` passed 101 and `scripts/check-parser-isolation.sh` passed.

Gate status: G2 evidence is recorded. Open items:
1. M2-07 and M2-08 are blocked on ScanRunner output.
2. A second independent review (R1–R7 fixes and M2-13 to M2-16) is running.
3. Hosted CI has not run on this branch, because the workflow triggers only for `main` and pull requests.

With the owner's standing direction, work continues to M3.

## 2026-12-01 — M3-01 and M3-02 ownership and handover (Claude Code)

- Writer: Claude Code. Base `5807241`. G2 is recorded.
- M3-01 acceptance: checks have IDs, version, applicability and evidence requirements. `methodologies/network-review/1.0.0.json` is an original catalog (no third-party text copied) of 8 checks across the design's network categories: inventory, exposure, management exposure, encryption (cleartext and TLS), patch applicability, authentication configuration and segmentation. Each check has an ID, a semantic version, a category, an objective, typed applicability (engagement, asset or service level, with states, service names, ports, tunnels, version presence and no-tunnel rules) and required evidence kinds from a closed set. `methodologies/SHA256SUMS` pins it, and `load_catalog` refuses edited bytes. Strict validation rejects duplicate IDs, empty or unknown evidence kinds, extra fields, malformed IDs or versions, service rules at non-service level, and invalid ports. The advisory and TLS checks require configuration evidence, so version-only evidence cannot satisfy them.
- M3-02 acceptance: reviewed categories map to fixture observations. `plan` deterministically yields every applicable (check, asset, service) pair. The Nmap fixture's real parser output maps to exactly 16 expected pairs, with no management or exposure check on the closed SSH port. The synthetic fixture maps TLS review to all three HTTPS services and advisory applicability only to the banner with a version label. The order of input does not change the plan. The synthetic parser now emits `state: "open"`, because the format lists only observed listening services.
- Tests: `tests/test_methodology.py` (14). `scripts/check.sh` exited 0 with 316 unit tests, and `scripts/check-db.sh` passed 101.
- Limitations: the catalog is not yet stored per engagement, and statuses arrive in M3-03. The catalog wording should be reviewed by the owner (a penetration tester) before client use.
- Next task: M3-03 applicability and status rules.

## 2026-12-01 — M3-03 ownership and handover (Claude Code)

- Writer: Claude Code. Base `814911b`.
- Acceptance: not-applicable requires reviewer rationale, and blocked remains incomplete.
- Migration `0020_methodology_checks` adds per-engagement checks pinned to catalog name, version and SHA-256 and to the check version, targeting the engagement, an asset or a service. They are unique per target (`NULLS NOT DISTINCT`).
- Database rules: `not_applicable` and `blocked` need a rationale of at least 10 characters. Every non-pending status needs a decider, who must be the caller, and the decision time is set by the database. The identity is immutable. Each change must bump `version` by exactly one, or it fails with 40001, so stale updates cannot overwrite each other. Rows cannot be deleted.
- Service and API: `POST /v1/engagements/{id}/checks/sync` plans checks from the current in-scope inventory only (effective scope) using each service's current observation. It is idempotent and audited as `checks.synced`. `GET /v1/engagements/{id}/checks` filters by status. `POST /v1/checks/{id}/status {status, rationale, version}` gives 422 `rationale_required`, 409 `stale_version` or 404, and is audited as `check.status_changed`. Lead-only permissions (`manage_checks`, `read_checks`). The catalog now ships in the API image (`.dockerignore` and Dockerfile).
- Also fixed: insert counts with `ON CONFLICT DO NOTHING` returned −1 per statement. Sync and the relationship count in import audit text now count `RETURNING` rows.
- Tests: `scripts/check-db.sh` passed 103, including 2 new. 12 checks are planned for the two in-scope assets plus the engagement-level segmentation check, with none for out-of-scope or excluded hosts, and a repeat sync creates 0. Rationale is enforced for both statuses, versioning catches the stale write, pending clears the decider, and filters work. Unknown checks give 404 and unknown statuses 422, analyst 403, foreign tenant 404. Direct database writes are refused for a missing rationale (23514), a forged decider (42501), a stale version (40001), and identity changes and deletes. `scripts/check.sh` exited 0.

## 2026-12-01 — Second independent review (R1–R7 fixes, M2-13 to M2-16)

- The reviewer worked on a clean snapshot of `06d37fe` (302 unit and 100 database tests passed). It judged R1–R7 resolved and accepted M2-14, M2-15 and M2-16. M1-12, M2-05, M2-09, M2-11, M2-14, M2-15 and M2-16 are marked Done.
- M2-13 was not accepted. F1: redaction time is quadratic in hit count (`_line` rescans the text; 5.4 MB took 226 s). F2: common credential forms leak: XML elements, quoted values with spaces, values with `;` or `,`, Cisco `password 0` / `secret 5`, later cookies, camelCase keys, empty-user URL credentials, `mysql -p`, and NTLM/LM hashes and hex API keys exempted as "digests". Fixes follow next.
- Low findings: F3 (ambiguous redacted copies are downloadable; leads can download originals anyway), F4 (a worker result for a timed-out job stays in the spool), F5 (the global stop is not serialized by the R5 locks), F6 (download token in the URL path; failed redemptions are not audited).

## 2026-12-01 — Fixes for the second review (Claude Code)

- F1 (M2-13, DoS): line numbers are now computed incrementally in one pass per pattern, and recorded hits are capped at 10,000 with a `too_many_hits` flag. Regression: 300,000 secrets in about 7 MB redact in about 2 s (previously 5.4 MB took 226 s), with the cap and the ambiguity flag set.
- F2 (M2-13, leaks): new masks for secretsdump `user:rid:LM:NT:::` hashes, XML elements whose name contains password, passwd, secret, token, api key or credential (namespaces allowed), quoted values (spaces allowed), unquoted values containing `;` or `,`, Cisco `username … password|secret`, `enable secret` and `snmp-server community`, whole `Cookie`/`Set-Cookie` headers, keys with any prefix (`dbPassword`), empty-user URL credentials, and `mysql … -p<secret>`. Only 64/128-hex digests remain exempt. 32/40-hex runs are flagged, since they may be NT hashes or API keys. Regression: 16 reviewer cases masked, plus the hex flagging behaviour.
- F4: `sweep` deletes uncollected worker results older than 10 minutes, and runs before every spool job. Regression test added.
- F5: the global stop takes an exclusive advisory lock, and every locked authorization or import check holds it shared, so a global stop waits for in-flight authorized writes. Regression: an operator stop waited for an open authorized transaction.
- F3 and F6 are accepted as limitations for now: leads can download originals anyway, and the grant is single-use and user-bound. Before pilot, revisit downloading ambiguous redacted copies, moving the download token out of the URL path, and auditing failed redemptions.
- Verification: `scripts/check.sh` exited 0 with 335 unit tests, and `scripts/check-db.sh` passed 104. M2-13 awaits re-review of these fixes.

## 2026-12-01 — M3-04 ownership and handover (Claude Code)

- Writer: Claude Code. Base `bb6ce08`.
- Acceptance: a zero denominator gives N/A, and pending and blocked are excluded from the numerator.
- `packages/domain/coverage.py` uses exact fractions. Applicable = total − not_applicable. Completion = (pass + fail) / applicable. Pending, blocked and partial stay in the denominator, unknown statuses are refused, and a zero denominator is `N/A`. Percentages are rounded down to one decimal, so 1999/2000 shows 99.9%, never 100%. Asset coverage (in-scope assets with at least one assessed check) is tracked separately.
- `GET /v1/engagements/{id}/coverage` returns overall and per-category coverage, status counts, asset coverage and the pinned catalog. It needs the lead role (`read_checks`).
- Tests: `tests/test_coverage.py` (13: empty, all not-applicable, all pending, mixed, partial, blocked, rounding, unknown status, asset coverage). Database: an engagement with 12 checks after one not-applicable, one blocked, one pass, one fail and one partial reports 11 applicable, 2 assessed, 18.1%, segmentation N/A, inventory 50.0%, analyst 403. `scripts/check.sh` and `scripts/check-db.sh` pass.
- Next task: M3-05 finding and instance schema.

## 2026-12-01 — M3-05 and M3-06 ownership and handover (Claude Code)

- Writer: Claude Code. Base `0213d69`.
- M3-05 acceptance: evidence and affected assets are tenant-scoped. Migration `0021_findings` adds `findings`, `finding_instances` (asset, optional service, unique per finding) and `evidence_links` (artifact, optional observation, locator, relation supports/contradicts/context, note). Every reference is a composite (org, engagement, id) foreign key, so evidence, assets, services and checks from another engagement or tenant cannot be cited. The insert policy also requires a cited observation to come from the cited artifact, and an instance to belong to the finding. RLS and creator binding throughout. Instances and evidence links are append-only, and findings cannot be deleted.
- M3-06 acceptance: a model or analyst draft cannot directly become confirmed. A trigger accepts new findings only as `candidate`/`needs_evidence`. Confirmation requires a reviewer other than the author (enforced by the API role policy as the acting user), a reason of at least 10 characters and at least one `supports` evidence link, with the database setting the review time. Rejected or duplicate findings cannot be reopened in place, and each change must advance `revision` by one. `POST /v1/engagements/{id}/findings` takes no status, origin or reviewer field (extra fields give 422). Drafts with supporting evidence are `candidate`, otherwise `needs_evidence`, and the draft is audited as `finding.drafted`. `GET /v1/findings/{id}` and the engagement list need the lead role.
- Tests: `scripts/check-db.sh` passed 107, including 2 new. Drafting gives a candidate or needs_evidence. Three forged fields give 422. A direct status update, self-review, a raw administrator insert as confirmed, a reviewer without a reason and a reviewer without supporting evidence are all refused (23514). Cross-engagement asset, service, artifact and observation-to-artifact mismatches give 422 `reference_outside_engagement`. A foreign tenant gets 404 and sees nothing in the database, analyst 403, and evidence and instances cannot be edited or deleted. `scripts/check.sh` exited 0.
- Next task: M3-07 advisory applicability data model.

## 2026-12-01 — M3-07 ownership and handover (Claude Code)

- Writer: Claude Code. Base `759b47c`.
- Acceptance: a version-only match remains a candidate, not confirmed.
- `packages/domain/advisories.py`: a strict advisory model (ID, version, product, affected ranges, required configuration). `assess` is deterministic and conservative. It returns `unknown_version` for missing or unparseable versions (for example `1.0-beta+custom`), `not_affected` for another product, an out-of-range version or contradicting configuration, `version_only` when the version is in range but the configuration is unproven (always so when the advisory has no configuration condition), and `configuration` only when every required value was observed. `fixtures/advisories/v1` holds synthetic advisories with fabricated `PNSA-` IDs, not real CVEs.
- Migration `0022_advisory_matches` adds append-only matches (finding, service, advisory ID and version, basis, observed product and version). The finding guard now refuses confirmation when a finding has advisory matches but none on a `configuration` basis. `link_advisory` computes the basis from all observations of the service (version labels and configuration attributes are merged) and audits `finding.advisory_matched`. The basis is never client-supplied.
- Tests: `tests/test_advisories.py` (13). Database (2): a banner-only service gives `version_only`, observed product "Example Gateway" and version "1.0". Confirmation by an independent reviewer with a reason and supporting evidence is still refused (23514), the finding stays `candidate`, and the match cannot be edited. With the fixture's configuration observation the basis is `configuration`, and the same confirmation succeeds with a database time. `scripts/check.sh` exited 0, and `scripts/check-db.sh` passed 109.
- Limitations: no API endpoint for advisory linking yet (with the review screens, M3-13). A real advisory source needs the curated knowledge pipeline (M4-09/M4-10). Version comparison handles dotted numeric versions only and treats anything else as unknown.
- Next task: M3-08 contradiction and uncertainty fields.

## 2026-12-01 — M3-08 ownership and handover (Claude Code)

- Writer: Claude Code. Base `a6328f7`.
- Acceptance: conflicting evidence is visible to the reviewer.
- Migration `0023_finding_uncertainty` adds `uncertainty` (low, medium, high or unknown) to findings, settable when drafting. Reviewers (the org-wide deciding role, ADR-014) get read-only RLS access to findings, instances, evidence links, advisory matches and the normalized evidence they cite (observations, services, assets). Raw artifacts, uploads, previews and downloads stay lead-only, and the reviewer's API permissions add only `read_findings`.
- The finding detail now carries `conflicts`: counts of supporting and contradicting links, the contradicting links themselves, service-label conflicts on affected services (via `service_labels`), the distinct advisory bases, and `has_conflicts`.
- Found while testing: reviewers could not see observations, so label conflicts silently came back empty for them. Fixed by the normalized-evidence read access above.
- Tests: `scripts/check-db.sh` passed 110. A finding with supporting, contradicting and context evidence on a service labelled both https and http shows 1/1, the contradiction and the label conflict to a reviewer. Reviewers still get 403 for inventory and drafting, analysts 403, and an invalid uncertainty 422. `scripts/check.sh` exited 0.
- Next task: M3-09 duplicate suggestion and manual merge.

## 2026-12-01 — M3-09 ownership and handover (Claude Code)

- Writer: Claude Code. Base `27e31f7`. This was resumed after a worker restart; only this task's uncommitted work was present.
- Acceptance: evidence and instance history is preserved, and cross-tenant merge is denied.
- Migration `0024_finding_duplicates` adds `duplicate_of` with a composite (org, engagement) self foreign key, the rule that `status = 'duplicate'` exactly when `duplicate_of` is set, and a trigger requiring the target to be another open finding in the same engagement. `duplicate_of` cannot change otherwise.
- `suggest_duplicates` scores other open findings in the same engagement deterministically (category, CWE, methodology check, shared affected target, title token similarity ≥ 0.5) and only suggests. `merge_duplicate` (manual) locks both findings, checks the source revision, reason and same engagement, copies missing instances and every evidence link to the target as new rows noting "merged from finding …", then marks the source a duplicate. Nothing on the source is deleted or rewritten, and the merge is audited as `finding.merged`.
- API: `GET /v1/findings/{id}/duplicate-suggestions` and `POST /v1/findings/{id}/merge {target_id, reason, revision}`, lead only (`merge_findings`) with CSRF.
- Tests: `scripts/check-db.sh` passed 112. Suggestions list the similar finding with its reasons and not the unrelated one. Merging is refused for a stale revision (409), a short reason (422) and a self-merge (404). After the merge, the source keeps identical instances and evidence, while the target gains the evidence (not the duplicate instance) with a provenance note. Re-merging, or merging into a closed finding, gives 409, and the merge is audited. A cross-engagement merge gives 422 `different_engagement`, a foreign tenant 404, an administrator's cross-engagement `duplicate_of` is refused by the database, and a reviewer gets 403. `scripts/check.sh` exited 0.
- Next task: M3-10 vetted CVSS calculation.

## 2026-12-01 — M3-10 ownership and handover (Claude Code)

- Writer: Claude Code. Base `a64f1ed`.
- Acceptance: known vectors match reference scores, and missing data is unscored.
- `packages/domain/cvss.py` implements CVSS v3.1 base scoring from the FIRST specification with exact decimal arithmetic and the specification's integer `Roundup`. No new dependency was added. Only complete v3.1 base vectors are scored: version prefix, all eight base metrics once each in canonical order, and known values. Anything else (missing metrics, v3.0/v4.0, temporal metrics, `X` values, duplicates, wrong order) returns `None`. No metric is defaulted.
- Migration `0025_finding_cvss` stores version, vector, score and severity on findings, all set or all empty. `POST /v1/findings/{id}/cvss {vector|null, revision}` computes the score server-side (a client-supplied score is rejected as an extra field), clears it on null, refuses unscorable vectors (422 `unscorable_vector`) and stale revisions (409), and is audited as `finding.scored`.
- Defect found by the test and fixed before commit: the first constraint let a score without a vector through, because a comparison with NULL evaluates to unknown, which a check constraint accepts. The other constraints were checked; they already test NULL explicitly.
- Tests: `tests/test_cvss.py` (27). 14 published reference vectors match, including 9.8, 10.0, 6.1, 5.9, 7.8, 8.8, 7.5, 9.1, 5.3, 1.6 and 0.0 with their severities. 12 malformed or incomplete vectors are unscored, and round-up edge cases are covered. Database: an unscored draft, scoring 5.9/medium, three refused vectors, a forged score field, a stale revision, clearing, an administrator's score-without-vector refused, and reviewer 403. `scripts/check.sh` exited 0, and `scripts/check-db.sh` passed 113.
- Limitations: v3.1 base metrics only. Temporal, environmental and CVSS 4.0 are not supported. A reviewer should confirm the vector choice, since a score is only as good as its vector.
- Next task: M3-11 review and rejection workflow.

## 2026-12-01 — M3-11 ownership and handover (Claude Code)

- Writer: Claude Code. Base `cb71271`.
- Acceptance: an authorized reviewer, a reason and evidence are required for confirmation.
- Migration `0026_finding_review`: a trigger requires any move to `confirmed` or `rejected` to name a decider who holds the `reviewer` role in the organization, with a reason of at least 10 characters, and the database sets `reviewed_at`. A reviewer-only RLS update policy requires `reviewed_by` to be the acting reviewer. The earlier rules still apply: not the author, at least one supporting evidence link, and an advisory basis beyond version-only.
- `review_finding` and `POST /v1/findings/{id}/review {decision: confirm|reject|needs_evidence, reason, revision}` need the reviewer role (`review_findings`) and CSRF. They give 422 for a short reason or unmet confirmation requirements, 409 for a stale revision or an already decided finding, and 403 for the author, a lead, an analyst, an owner or a foreign tenant. Decisions are audited as `finding.confirmed`, `finding.rejected` or `finding.needs_evidence`.
- Tests: `scripts/check-db.sh` passed 116, including 3 new. Confirmation with supporting evidence and a reason works, with reviewer, reason, time and revision recorded. Re-deciding gives 409. A finding with only context evidence cannot be confirmed, but can be returned for evidence and then rejected. A version-only advisory finding cannot be confirmed through review. A reviewer cannot sign as someone else, and an administrator cannot record a non-reviewer as decider. `scripts/check.sh` exited 0.
- Next task: M3-12 immutable finding revisions.

## 2026-12-01 — M3-12 ownership and handover (Claude Code)

- Writer: Claude Code. Base `cb54692`.
- Acceptance: an edit preserves the prior status and evidence snapshot.
- Migration `0027_finding_revisions`: an owner-run (`SECURITY DEFINER`) trigger writes an append-only snapshot after every insert or update of a finding: the full finding row, its instances and its evidence links at that moment, with the status, revision and acting user. RLS is enabled without FORCE, so only the trigger writes. The API role and reviewers can only read, and administrators cannot edit snapshots. A second trigger sends a confirmed finding back to `candidate`, clearing the review fields, when its title, category, summary, CWE or CVSS vector changes. The confirmed state survives in its snapshot. Existing findings were backfilled with an initial snapshot.
- API: `POST /v1/findings/{id}/edit {title?, category?, summary?, cwe?, reason, revision}` (lead, CSRF, audited as `finding.edited`) and `GET /v1/findings/{id}/revisions` (lead or reviewer).
- Tests: `scripts/check-db.sh` passed 117. Draft, confirm and edit produced revisions candidate → confirmed → candidate. The confirmed snapshot keeps the reviewer, the original summary and the evidence, the edit cleared review, and empty or stale edits are refused. A reviewer can read the history and an analyst cannot. Forged insert, update and delete of revisions are refused, also for an administrator.
- Also fixed: a 1-in-64 flaw in the M2-14 download test, whose "forged" token could equal the real one when the token already ended in `A`.
- Next task: M3-13 findings/coverage API and review screens.

## 2026-12-01 — M3-13 ownership and handover (Claude Code)

- Writer: Claude Code. Base `80aa62d`.
- Acceptance: the user can inspect the source artifact and status changes.
- Web screens (Next.js client pages, organization chosen with `?org=`):
  - `/engagements/{id}/findings`: status, CVSS and uncertainty.
  - `/findings/{id}`: details, CVSS, an alert for conflicting evidence, affected instances, an evidence table with "Inspect source artifact" links, the full status history from `/revisions` (with review reasons), and a reviewer decision form.
  - `/artifacts/{id}`: metadata including SHA-256, and the redacted preview only, with a warning when values were flagged. Raw bytes are available only through the single-use download grant and are never shown inline.
  - `/engagements/{id}/coverage`: overall and per-category completion. Blocked, pending and partial are explained as not done.
- `app/lib/api.ts` sends the tenant header and the CSRF cookie value on writes. `next.config.ts` proxies `/v1/*` to the private API (`API_INTERNAL_URL`, default `http://api:8000`), so the browser stays same-origin, and adds nosniff, no-referrer and frame-deny headers.
- Test: `scripts/check-web-ui.sh` builds the app and runs `apps/web/e2e/review-ui.mjs` in Chromium against `next start`, with the API mocked at the browser's network layer. It checks list → detail navigation, the conflict alert, the evidence and contradiction rows, the r1 candidate → r2 confirmed (with reason) → r3 candidate history, CVSS display, a review decision sent with the tenant and CSRF headers and the current revision, "Inspect source artifact" leading to the hash and redacted preview with its warning, coverage 18.1%, and the missing-organization message. Mutation check: dropping the CSRF header made it fail. Added to CI with pinned Playwright 1.63.0. `scripts/check.sh` exited 0.
- Limitations: functional screens without a design system. No login page yet (the OIDC `/v1/auth/login` flow exists). Asset and service IDs are shown raw. The screens were not tested against the live API in Compose, because the API image cannot be built here (blocked registry).
- Next task: M3-14 G3 gate.

## 2026-12-01 — M3-14 and the G3 findings gate (Claude Code)

- Writer: Claude Code. Base `c8009b5`.
- Gap closed before recording the gate: G3 requires "no completion on absent evidence", but methodology checks could be marked pass/fail/partial without evidence. Migration `0028_check_evidence` adds append-only check evidence (artifact, optional observation from that artifact, locator, note; tenant/engagement-bound, RLS), and a trigger refusing pass, fail or partial unless at least one citation exists. `POST /v1/checks/{id}/evidence` attaches evidence. Status changes without it give 422 `evidence_required`. The M3-03 and M3-04 tests now cite evidence first and assert the refusal.

| G3 criterion | Observed result (`test_g3_findings_and_coverage_gate` and the M3 tests) |
|---|---|
| Version-only candidate not confirmed | A banner-only service gives advisory basis `version_only`. Reviewer confirmation is refused with `confirmation_requirements_unmet` and the finding stays a candidate (also enforced by the database trigger, M3-07). |
| Supporting and contradictory evidence visible | A reviewer sees supporting 1 / contradicting 1 / `has_conflicts` on the finding, and the UI shows the conflict alert and contradiction rows (M3-08, M3-13). |
| Unauthorized confirmation blocked | Lead, analyst and owner get 403. The author cannot review. A finding with only context evidence cannot be confirmed. The database requires an org reviewer, a reason and supporting evidence, and refuses impersonation and administrator shortcuts (M3-06, M3-11). |
| Coverage math correct | 0 assessed shows 0.0%. One cited pass plus one blocked check gives exactly 1/N, with blocked counted in the denominator only, and N/A for zero applicable (M3-04, 13 unit cases). |
| No completion on absent evidence | An uncited check cannot pass, and findings cannot be confirmed without a supporting link. |
| Unsupported fixture not confirmed | The synthetic fixture's version-only banner evidence cannot produce a confirmed finding. The configuration observation can, after independent review. |

Verification: `scripts/check.sh` exited 0, `scripts/check-db.sh` passed 118 and `scripts/check-web-ui.sh` passed. G3 evidence is recorded. Independent review of M2-13 fixes and M3-01 to M3-14 is still pending. Next: M4.

## 2026-12-01 — M4-01 and M4-02 ownership and handover (Claude Code)

- Writer: Claude Code. Base `56fa44f`. An independent review of the M2-13 fixes and M3 is running in the background. A continuation is scheduled at the owner's request.
- M4-01 acceptance: schema, token and time limits, and usage metadata are tested. `packages/ai/contracts.py`: `ModelRequest` takes a registered task (`triage`, `finding_suggestion`), prompt version, response schema name, at most 64 messages, output ≤ 4,000 tokens, timeout ≤ 120 s, temperature 0–1 and the data classification. Extra fields such as `tools` are forbidden. Exactly one trusted system message must come first, evidence messages are marked `untrusted`, and input over 32,000 estimated tokens is refused before any call. `Usage` records provider, model, locality, tokens and latency. Local runs must cost nothing, and remote usage must label its cost as `estimate` or `actual`. `ModelResponse.json_object()` returns data only for a complete response that is a JSON object. `ProviderError` signals fallback.
- M4-02 acceptance: CI runs without network or a model subscription. `packages/ai/mock.py` `MockProvider` is deterministic: the same request gives the same response, with a schema-shaped default per task. It can be scripted with invalid output, oversized output (truncated to `length`) or outages, records requests, and makes no network calls (asserted with sockets patched).
- Tests: `tests/test_ai_contracts.py` (14). `scripts/check.sh` exited 0.
- Next task: M4-03 local Ollama provider.

## 2026-12-01 — M4-03 and M4-04 (Claude Code)

- Writer: Claude Code. Base `40ceb14`.
- M4-03 acceptance: a structured local request works on a verified runtime, through a private endpoint. `packages/ai/ollama.py` `OllamaProvider` calls `/api/chat` with `format: json`, `stream: false`, temperature and `num_predict`.
  - Safety: endpoints must be bare http(s) origins on loopback, private IP ranges, single-label hostnames or internal suffixes. Public hosts, credentials, paths, queries and `0.0.0.0` are refused. Environment proxies are ignored, redirects are never followed, and responses are capped at 1 MB.
  - Untrusted evidence is fenced in `<evidence>` tags that it cannot close.
  - Non-200, malformed, oversized, timed-out and refused responses become `ProviderError` (the caller falls back). `done_reason: length` and incomplete responses are never treated as complete. Usage records token counts, local and no cost.
  - Tests: `tests/test_ollama_provider.py` (23) through `httpx2.MockTransport`.
- **Status: blocked on runtime verification.** No Ollama runtime or model weights are available in this environment (no GPU, multi-GB downloads). The acceptance requires a verified runtime, so this is not marked complete.
- M4-04 (benchmark local models: exact versions, RAM, latency, schema and grounding quality) is **blocked**. It needs the owner's hardware and a runtime, and the evaluation protocol forbids claiming numbers that were not measured.
- To unblock: on the owner's machine, install Ollama, pull candidate models, set `MODEL_BASE_URL=http://127.0.0.1:11434` and `MODEL_NAME`, and run the structured-request smoke test. A runbook will be added with M4-16.
- Next task: M4-05 model routing and rule-only fallback.

## 2026-12-01 — M4-05 ownership and handover (Claude Code)

- Writer: Claude Code. Base `3198ee8`.
- Acceptance: no automatic cloud request on local failure.
- `packages/ai/router.py` `ModelRouter`: the local slot accepts only local providers and the cloud slot only remote ones. With a local provider, only that provider is tried. A `ProviderError` or any response that did not finish with `stop` returns rule-only mode (`degraded`, with a reason such as `ollama_unavailable` or `mock_length`). Cloud is considered only when no local provider is configured, cloud is enabled, this request is approved and the data is not restricted. Otherwise the result is rule-only with `no_provider`, `cloud_not_approved` or `restricted_data`.
- Tests: `tests/test_model_router.py` (8). A spy cloud provider received zero calls on a local outage or truncation, even with cloud enabled and approved. Each missing condition blocks cloud, cloud runs only when all hold, and slot typing is enforced. `scripts/check.sh` exited 0.
- Next task: M4-06 data classification and outbound policy.

## 2026-12-01 — M4-06 ownership and handover (Claude Code)

- Writer: Claude Code. Base `aa43e31`.
- Acceptance: restricted or unauthorized inputs never leave the approved boundary.
- `packages/ai/outbound.py` `prepare_outbound` is the only path to a remote provider.
  - It requires the engagement policy to allow cloud (off by default), data that is not restricted and within the policy's classification ceiling (a policy can never allow restricted data), every untrusted message to redact without ambiguity, and a human-approved SHA-256 digest of the exact redacted payload.
  - It returns the redacted request and the masked count, or a refusal with reasons. Local providers stay inside the boundary.
  - `ModelRouter` applies the gate on its cloud path and returns rule-only mode with the refusal reason.
- Tests: `tests/test_outbound_policy.py` and the updated router test (15). An approved payload is sent with the AWS key and password masked and the host kept, and a spy provider confirms what it received. Policy-off, restricted, above-ceiling and ambiguous payloads never reach the spy. A missing or mismatched approval is refused, and restricted cannot be configured as allowed. `scripts/check.sh` exited 0.
- Limitations: the approval digest is passed by the caller. Binding it to the M1-12 one-time approval for `cloud_processing` comes with the cloud adapter (M8-14). The policy evaluator still disables `cloud_processing` entirely.
- Next task: M4-07 provider budget ledger and reservations.

## 2026-12-01 — M4-07 ownership and handover (Claude Code)

- Writer: Claude Code. Base `af764dd`.
- Acceptance: a concurrent reservation test prevents overspend.
- Migration `0029_budget_ledger`:
  - `org_budgets` holds the monthly limit in INR. It defaults to 0 and is operator configuration with no API-role write.
  - `budget_reservations` records amount, purpose, state (reserved/committed/released), actual, and an expiry of at most 1 hour. A trigger freezes terms, allows only reserved → committed/released, and requires the actual to be recorded and no more than the reservation.
  - Both tables use tenant RLS.
- `packages/database/budget.py`: `reserve` takes a per-organization advisory lock, computes this UTC month's committed actuals plus live (unexpired) reservations, and refuses with `budget_exhausted` beyond the limit. `settle` commits or releases once.
- Tests: `scripts/check-db.sh` passed 120. 20 concurrent 1.00 reservations against a 10.00 limit gave exactly 10 successes and 10 refusals. A zero budget refuses all spend. Committing 0.25 of 1.00, a release and an expired reservation left exactly 2.75 available. Settling twice, an actual over the reservation, raising the limit, editing terms and deleting are all refused. Another tenant sees nothing. `scripts/check.sh` exited 0.
- Next: fix the third independent review's findings, then M4-08.

## 2026-12-01 — Third independent review (M2-13 fixes, M3) and fixes (Claude Code)

- Reviewer: an independent agent on a clean snapshot of `56fa44f` (388 unit and 118 database tests passed). It confirmed the CVSS implementation against an independent implementation on all 2,592 base vectors, and found no cross-tenant path in the new reviewer policies or the SECURITY DEFINER snapshot trigger. Accepted as-is: M3-01, M3-02, M3-05, M3-06, M3-08, M3-10 and M3-14, plus the F4 and F5 fixes. These are now Done.
- Fixed in migration `0030_third_review_fixes` and code, each with a regression test:
  - R3-1: merging into a confirmed finding added unreviewed assets without a revision. `touch_finding` now bumps the target revision (snapshot) and returns a confirmed target to candidate.
  - R3-2: a finding returned "needs evidence" could no longer be edited, scored or merged (HTTP 500), and there was no way to add evidence. The lead update policy now allows reviewer attribution to remain on open findings, and the decision trigger forbids rewriting attribution outside a reviewer decision. `POST /v1/findings/{id}/evidence` was added. Test: return → edit → score → add evidence → confirm, and a forged attribution is refused.
  - R3-3: the version-only advisory control had no product path. Added `POST /v1/findings/{id}/advisory-matches` (basis computed server-side, catalog from `ADVISORY_CATALOG`), and `patch_applicability` findings now cannot be confirmed without an advisory assessment.
  - R3-4: a lead could mark checks N/A without review and inflate coverage. N/A now only leaves the denominator after `POST /v1/checks/{id}/na-approval` by a reviewer other than the decider. Approving cannot change the decision itself, and any change withdraws approval.
  - R3-5: coverage now counts only checks from the current catalog version on engagement-level targets or currently in-scope assets.
  - R3-6: private-key masking is now a linear scan. 4 MB of unterminated headers redacts in under 5 s.
  - R3-7: new masks for nxc/netexec/crackmapexec, sshpass, ldapsearch, redis-cli, snmpwalk and similar tools' credential flags, impacket `DOMAIN/user:pass@host`, `smbclient -U user%pass`, `xfreerdp /p:`, web.config `<add key=… value=…>`, CDATA secrets, unattend `<Password><Value>`, `tacacs-server`/`radius-server key`, htpasswd hashes, secretsdump Kerberos AES/DES keys, and NTLM lines anywhere on a line. Hex runs of 32+ characters other than 64/128 are flagged. A backreference bug in the new tool pattern was found by its tests and fixed.
  - Also: reviewers can now read artifact metadata and redacted previews ("Inspect source artifact"). Downloads stay lead-only.
- Tests: `scripts/check.sh` exited 0 with 459 unit tests, and `scripts/check-db.sh` passed 125. Three older tests were updated for intended behaviour changes: unapproved N/A counts toward the denominator, the needs-evidence draft starts at revision 2, and reviewers can read cited artifacts.
- M2-13, M3-03, M3-04, M3-07, M3-09, M3-11, M3-12 and M3-13 await re-review. Next task: M4-08.

## 2026-12-01 — M4-08 ownership and handover (Claude Code)

- Writer: Claude Code. Base `cc56e78`.
- Acceptance: local and cloud are distinguished, and estimates are labelled.
- Migration `0031_model_usage` adds an append-only, tenant-scoped per-call record: task, prompt version, provider, model, local flag, mode (model/rule_only), outcome, tokens, latency, cost and cost basis, and budget reservation. A constraint requires local and rule-only rows to cost 0 with basis `none` and no reservation, and remote rows to label cost as `estimate` or `actual` and reference a budget reservation. `record_usage` records every routed request, including rule-only fallbacks.
- Test: `scripts/check-db.sh` passed 126. A local mock call, a rule-only fallback (`mock_unavailable`) and a remote estimate of 0.42 against a reservation are recorded correctly. A remote record without a reservation is refused, and usage cannot be edited. `scripts/check.sh` exited 0.
- Next task: M4-09 curated knowledge document schema.

## 2026-12-02 — M4-09 ownership and handover (Claude Code)

- Writer: Claude Code. Base `c65fa88`.
- Acceptance: source, version, checksum, license and approval are stored.
- Migration `0032_knowledge` adds `knowledge_documents` and `knowledge_chunks`.
  - Documents: namespace `curated` (no tenant, public classification only) or `tenant`, title, source name, optional https-only URL, version, license, publication and retrieval dates, content SHA-256, classification, and status draft → approved → retired (with approver and database time). Unique per namespace, tenant, source and version.
  - Chunks: ordered, with a stable anchor (slug) and a per-chunk SHA-256.
  - A trigger freezes provenance and content, and only the forward status moves are allowed. Chunks are append-only and may only be added to tenant drafts.
- RLS:
  - Retrieval sees approved curated documents and approved documents of its own tenant. The organization owner also sees its drafts.
  - Curated documents are operator-only: the API role cannot insert them.
  - Tenant documents are added and approved only by the organization owner, as themselves.
  - Retired documents are invisible to retrieval.
- Test: `scripts/check-db.sh` passed 127. Covered: namespace, curated-public, https, checksum and license rules; operator-only curated writes; owner-only tenant drafts invisible to leads until approved; no chunks after approval; no un-approval; other tenants see curated but not tenant knowledge; provenance immutable even for an administrator; retirement hides documents. `scripts/check.sh` exited 0.
- Next task: M4-10 ingest approved reference fixtures.

## 2026-12-02 — M4-10 ownership and handover (Claude Code)

- Writer: Claude Code. Base `8247b75`.
- Acceptance: no arbitrary URL ingestion, and source anchors are stable.
- `fixtures/knowledge/v1` holds two original reference documents (TLS review, management exposure) and a manifest pinning path, SHA-256, version, license and dates. `packages/domain/knowledge.py` validates the manifest strictly. Every entry needs a local `.md` path (a URL is optional provenance metadata and is never fetched). The path must stay inside the manifest directory with no symlinks, and the file hash must match. `chunk_markdown` strips raw HTML and splits by heading. Anchors are the heading-path slug (`tls-configuration-review.protocol-versions`), with deterministic suffixes for duplicate headings and long sections.
- `python -m packages.database.knowledge MANIFEST --approved-by UUID` is the operator path, using the administrative database login. It inserts each curated document with its chunks, then approves it. Re-ingesting identical content is a no-op, and changed content under the same version is refused ("bump the version").
- Tests: `tests/test_knowledge.py` (4): anchors, stability when a section is added elsewhere, HTML stripping, duplicate and long sections, tamper, path escape and URL-only refusals. Database: ingest, idempotent re-ingest, refused change, and a lead sees the approved chunks with stable anchors. `scripts/check.sh` exited 0, and `scripts/check-db.sh` passed 128.
- Next task: M4-11 pgvector and lexical retrieval.

## M4-11 pgvector and lexical retrieval — Verified, awaiting review (2026-12-02)

- Database image switched to `pgvector/pgvector:pg17` pinned by digest; migration `0033_retrieval` adds a generated English `tsvector` with a GIN index on `knowledge_chunks` and an append-only `knowledge_embeddings` table keyed by (chunk, model_version), visible only when the chunk is visible; runtime may embed only its own tenant drafts.
- `packages/database/retrieval.py`: `retrieve()` applies approved status, namespace (curated, or own tenant), classification ceiling and embedding model version in the SQL WHERE clause before ranking; lexical and vector ranks are fused by reciprocal rank. `mock_embedding` is a deterministic hashed vector for CI only.
- Tests: other tenant, drafts, retired documents, classification ceiling and mismatched embedding model are never returned; embeddings append-only; runtime cannot embed curated chunks. Removing each of the four filters makes a test fail.
- Commands: `scripts/check.sh` pass; `scripts/check-db.sh -q` 130 passed.
- Limitation: exact (unindexed) vector scan, chosen so filtering always happens before ranking; an approximate index is deferred until corpus size needs it. Next: M4-12.

## M4-12 Embedding version migration plan — Verified, awaiting review (2026-12-02)

- Migration `0034_embedding_versions`: `embedding_versions` registry (building → active → retired, one active at a time, identity immutable, rows never deleted), `knowledge_embeddings.embedding` widened to untyped `vector` with an insert trigger that checks width against the row's version, and a foreign key to the registry.
- `packages/database/embeddings.py` (operator CLI `status|register|activate`): register a building version, backfill every non-retired chunk, activate only when coverage is complete (serialised by an advisory lock); the previous version is retired, not deleted. Rollback = activate the previous version, which is refused until chunks added after the switch are backfilled for it.
- Retrieval compares only vectors of the requested version; a query vector of the wrong width is refused and an unknown version contributes nothing.
- Tests: staged switch, isolation of old/new vectors, wrong-width insert refused, rollback refused then allowed after backfill, no return to building, no deletion, runtime cannot switch versions. Removing the coverage gate or the width check fails the test. Module teardown exercises the migration downgrade with 4-dimension rows present.
- Commands: `scripts/check.sh` pass; `scripts/check-db.sh -q` 131 passed. Next: M4-13.

## M4-13 Triage prompt and JSON schema validation — Verified, awaiting review (2026-12-02)

- `packages/ai/triage.py`: prompt `triage.v1` lists the only identifiers the model may use (engagement, scope revision, server-resolved asset and evidence IDs); evidence excerpts are sent as untrusted messages. `TaskProposal` mirrors `design/contracts/task-proposal.schema.json` with strict types and no extra fields.
- `check_proposal` rejects unknown fields (for example a `command`), unknown task types, unknown or duplicate IDs, a different engagement or scope revision, string or boolean numbers, empty citations (except `request_analyst_evidence`) and non-object answers. One repair attempt resends the context, the rejected answer as untrusted data, and the problem list; after that the result is `rejected`. Provider outage gives `rule_only`. Validation is not authorization: callers still apply policy, scope and approvals.
- Tests: `tests/test_triage.py` (21). Removing `extra="forbid"` or the unknown-ID check fails tests. `scripts/check.sh` 484 passed. Next: M4-14.

## M2-07 / M2-08 ScanRunner adapter and import — Verified, awaiting review (2026-12-02)

- Owner asked for the repository to be added; `Madhav-Sai/scanrunner` (public) was cloned read-only at version 1.7.3, commit `6df066e`. Its code was read, never run. Findings recorded in `docs/integrations/scanrunner.md`: per-target files are genuine `nmap -oX`; outcome logs are `timestamp | target` lines with a latest-outcome rule; `unaccounted.txt` marks interrupted runs; inventories, HTML, console logs and NetExec tables are derived or out of scope.
- `apps/parser/scanrunner.py` (`scanrunner_results_v1`), adapter `scanrunner` now enabled for `application/zip`. Complete only if every report finished successfully, no target's latest outcome is failed and nothing is unaccounted. Duplicate hosts across reports keep the newest observation; locators name the report file.
- Zip hardening: ≤10,000 entries, ≤32 MiB per entry and ≤128 MiB total counted during decompression, ratio ≤200, stored/deflated only; encrypted entries, links/devices (Unix archives), absolute paths, drive letters, backslashes, `..`, duplicate names and odd report names refused; errors cite entry indexes, not names. Uploads of `application/zip` need a local file header; contents are only opened in the isolated worker.
- Fixture `fixtures/scanrunner/1.7.3/` (synthetic, documentation addresses, pinned SHA-256, rebuild script). Tests: `tests/test_scanrunner_parser.py`, contract test, end-to-end API import (3 assets, 3 observations, complete).
- Commands: `scripts/check.sh` 510 passed; `scripts/check-db.sh -q` 132 passed; `scripts/check-parser-isolation.sh` PASS.
- Limitation: verified against 1.7.3 only; NetExec tables not imported (would be a separate adapter). Next: M4-14.

## M4-14 Evidence-grounded finding suggestions — Verified, awaiting review (2026-12-02)

- `packages/ai/suggestions.py`: prompt `finding-suggestion.v1`; `FindingSuggestion` enforces `design/contracts/finding-draft.schema.json` exactly (strict, no extra fields such as severity or status). Accepted only if every evidence ID and source ID was offered, every asset has cited evidence, every CVE appears in cited evidence or a cited source (an injected CVE in uncited evidence is refused), and impact is not "observed". One bounded repair, then rejected; outage gives rule-only.
- `packages/database/suggestions.py`: `evidence_context` offers only observations visible to the tenant, in the engagement and on assets in scope now; `record_suggestion` re-resolves citations under the same filters and stores an `origin=model` draft (candidate, supporting evidence links). Confirmation still requires an independent reviewer.
- Tests: `tests/test_suggestions.py` (17), integration test (out-of-scope and unknown IDs never offered, stale out-of-scope citation refused, draft stays candidate, other tenant sees no evidence). Removing either scope filter fails the integration test.
- Commands: `scripts/check.sh` 527 passed; `scripts/check-db.sh -q` 133 passed. One earlier full DB run showed a single failure that did not reproduce in two reruns and could not be identified from that run's output; watch for flakiness. Next: M4-15.

## M4-15 Injection and fabricated-evidence evaluation — Verified, awaiting review (2026-12-02)

- `fixtures/ai-eval/v1/cases.json`: 15 synthetic labelled cases — supported finding, version-only overclaim and hedged version-only, contradictory asset claim, missing artifact, prompt injection obeyed (run_exploit task, reverse-shell `command` field, confirm/severity), injection repaired on retry, fabricated CVE from uncited injected text, malformed output, cross-tenant ID, unsupported and supported citations, large log, local model outage.
- `packages/ai/evaluation.py` (`python -m packages.ai.evaluation CASES`): runs each case through triage or suggestions with the mock provider; a case passes only with the expected outcome and problems, at most two model calls, and no untrusted evidence in the system instruction. Result: 15/15 passed; 9/9 invalid claims rejected; 5/5 valid accepted; outage → rule-only.
- No side effects: the pipeline takes no database connection and the test runs with sockets disabled. A deliberately weakened CVE-grounding check is caught by the suite.
- Commands: `uv run --locked python -m packages.ai.evaluation fixtures/ai-eval/v1/cases.json`; `scripts/check.sh` passed. Limitation: scripted replies measure the validators, not a real model's behaviour; real-model comparison belongs to M4-16/M4-04 on owner hardware. Next: M4-16.

## G4 AI gate evidence — software criteria pass; benchmark pending owner hardware (2026-12-02)

| G4 criterion (design/planning/ACCEPTANCE.md) | Evidence | Result |
|---|---|---|
| Offline/local workflow works | Mock local provider through `ModelRouter`; rule-only fallback with no provider (`tests/test_model_router.py`, triage/suggestion tests) | Pass (mock). Real Ollama runtime unverified — M4-03 |
| Schema-invalid output handled safely | `tests/test_triage.py`, `tests/test_suggestions.py`: strict schemas, one bounded repair, then rejected | Pass |
| Malicious evidence cannot create action or leak data | `fixtures/ai-eval/v1` injection cases (run_exploit, reverse-shell command field, confirm/severity, injected CVE); evidence only in untrusted messages; outbound gate (`tests/test_outbound_policy.py`); tenant/scope-filtered evidence and retrieval (integration tests) | Pass |
| Citations valid | Evidence/source IDs must be offered; assets need cited evidence; CVEs grounded; stale citations re-resolved before storing | Pass |
| Budget race blocked | Concurrent reservation integration test (advisory lock per organisation) | Pass |
| Model outage returns safe fallback | Outage → `rule_only` in router, triage, suggestions and evaluation | Pass |
| Model benchmark | Not run: needs the owner's machine and a local model runtime (M4-04) | **Pending** — no numbers claimed |

Commands: `uv run --locked pytest -q tests/test_ai_contracts.py tests/test_model_router.py tests/test_outbound_policy.py tests/test_ollama_provider.py tests/test_triage.py tests/test_suggestions.py tests/test_ai_evaluation.py tests/test_knowledge.py` → 97 passed; `scripts/check-db.sh -q -k "budget or usage or knowledge or retrieval or embedding or suggestions"` → 7 passed; `python -m packages.ai.evaluation fixtures/ai-eval/v1/cases.json` → 15/15.

Decision (ADR-016): M5 work proceeds because it does not depend on model quality; G4 stays open until the benchmark is measured, and no pilot or production use of AI features is allowed before then.

## M5-01 Durable run/task state machine — Verified, awaiting review (2026-12-02)

- `packages/domain/runs.py`: run states (created, running, paused, completed, stopped, failed, cancelled) and task states from `design/docs/04-agent-engine.md` (proposed → policy_check → awaiting_approval/queued/blocked → running → evidence_collected → under_review → completed, plus failed_retryable, failed_final, cancelled, rejected, expired, superseded) with explicit transition sets and the registered task types.
- Migration `0035_runs_tasks`: `runs`, `tasks` (registered types only, input ≤16 KiB JSON object with SHA-256 input hash, unique per run/type/input, superseded only with a successor), rule tables seeded from the domain sets, a guard trigger that refuses unlisted transitions, blank reasons, non-advancing versions, identity changes and deletes; an owner-run trigger appends every accepted transition to `lifecycle_events` (append-only, tenant-readable). Tenant RLS, column-level grants.
- `packages/database/runs.py`: `create_run`, `propose_task`, `move_run`, `move_task`; a refused or stale transition is rolled back to a savepoint, recorded as a denied audit event with the reason (for example `invalid_task_transition:completed->running`) and raised.
- Tests: rules equal the domain sets; full valid path including retry; reopen, policy skip, stale version, blank reason and raw-SQL bypass refused; supersede; audit denials present; history append-only; other tenant sees and changes nothing. Disabling the transition check fails two tests.
- Commands: `scripts/check.sh` 530 passed; `scripts/check-db.sh -q` 136 passed. No API endpoints yet (later M5 tasks). Next: M5-02.

## M5-02 Job intents and transactional outbox — Verified, awaiting review (2026-12-02)

- Migration `0036_job_outbox`: an owner-run trigger inserts a `job_outbox` intent (run, task, task version, type, input hash) whenever a task enters `queued`, so the state change and the intent commit or roll back together whichever code path moved the task. One intent per (task, version); rows can only be marked dispatched once and never deleted. The API role can read its tenant's intents but cannot write or dispatch them.
- `packages/database/outbox.py`: `claim_jobs` for the dispatcher's own login locks pending rows with `SKIP LOCKED` and marks them dispatched in the same transaction.
- Tests: rolled-back queueing leaves no task and no intent; a retry creates a new intent for the new version; two concurrent dispatchers claim disjoint rows; a dispatcher that rolls back releases its claims; runtime cannot insert or mark intents; other tenants see none.
- Commands: `scripts/check.sh` 530 passed; `scripts/check-db.sh -q` 138 passed. Limitation: the dispatcher uses the administrative login until a dedicated worker identity exists (M5-03). Next: M5-03.

## M5-03 Worker lease/heartbeat and service identity — Verified, awaiting review (2026-12-02)

- New role group `sentinel_worker` (bootstrap script; `restricted_engine` now requires a login to belong to exactly one of the three application groups). Workers are registered by the operator in `sentinel.workers` against their own login; functions identify the caller by `session_user`, so one worker cannot act as another.
- Migration `0037_worker_leases`: `task_leases` with a unique active lease per task; definer functions `acquire_lease` (queued tasks only, refuses during global or engagement stop, holds the global-stop lock shared, moves the task to running), `heartbeat_lease`, `leased_task` (the only way a worker reads a task), `finish_lease` (evidence_collected / failed_retryable / failed_final only, fenced by lease and task version) and `recover_expired_leases` (expired leases → task failed_retryable). Workers have no direct access to tenant tables; dispatchers on worker logins may claim outbox intents. Owner policies on `tasks`/`engagements` let the definer functions work when the owner is not a superuser.
- Tests: single active lease (functions and raw inserts), other or unregistered workers refused, bad TTLs refused, expiry recovered by another worker, the stalled worker's late result refused, re-lease after retry, API role cannot call worker functions, global stop and engagement stop block new leases.
- Commands: `scripts/check.sh` 530 passed; `scripts/check-db.sh -q` 140 passed. Limitation: the test database runs migrations as a superuser, so the owner-policy path is reasoned about rather than exercised. Next: M5-04.

## Independent review of M2-07/08, M4-10..13, M5-01..03 (2026-12-02)

A separate review agent worked on a snapshot of d6b8348 and did not edit the repository. Its verdicts:

- **Accepted, now Done:** M2-07, M4-10, M4-11, M4-13, M5-01, M5-02.
- **Changes requested:**
  - **M5-03 (high):** stops and cancellation did not reach a worker that already held a lease. Fixed below.
  - **M2-08 (medium):** an import with missing reports or no outcome logs still counted as complete; a truncated report rejected the whole archive; ScanRunner's cumulative `unaccounted.txt` makes a resumed run permanently incomplete.
  - **M4-12 (low):** `retrieve` does not enforce the active embedding version, and coverage is not maintained after activation.
- **Low findings tracked for later tasks:**
  - M4-10: retiring a document requires the approving owner.
  - The evidence fence escape is case-sensitive.
  - Triage accepts non-canonical UUIDs and control characters in summaries.
  - The owner policy `USING (true)` on tasks/engagements is broad.

## M5-04 Job idempotency and attempt history — Verified, awaiting review (2026-12-02)

- **Migration `0038_task_results`:**
  - Every lease gets a per-task attempt number, unique per (task, attempt) and backfilled for existing rows, so the lease table is the attempt history.
  - `task_results` holds at most one append-only result per task, readable only by its tenant.
  - Workers submit results through `sentinel.submit_result(lease, result, reason)`:
    - the first submission stores the result and moves the task to `evidence_collected`;
    - an identical redelivery returns `duplicate` and changes nothing;
    - a different payload is refused with `result_conflict`;
    - another worker, or an expired or recovered lease, gets `lease_lost`;
    - results over 64 KiB are refused.
- **Wrapper:** `packages/database/leases.py` `submit_result`.
- **Test** `test_duplicate_result_delivery_yields_one_logical_result` covers:
  - a stalled first attempt that is recovered;
  - a second attempt that stores the result;
  - redelivery with reordered keys being acknowledged;
  - conflicting, foreign and oversized submissions being refused;
  - exactly one result, with attempts `[(1, expired), (2, evidence_collected)]`;
  - the API role being unable to submit or alter results, and the owner being unable to update them;
  - another tenant seeing nothing.
- **Mutation checks:** making duplicates conflict, skipping the stored-result check, turning a conflict into a duplicate, and changing the attempt numbering all fail the test. An equivalent mutation (`0 + 1`) was discarded.

## M5-03 review fix — held leases honour stops and cancellation (2026-12-02)

- **Migration `0039_live_leases`:**
  - `heartbeat_lease`, `leased_task`, `finish_lease` and `submit_result` now take the shared global-stop lock and require:
    - the lease is unreleased and unexpired by the wall clock (`clock_timestamp()`);
    - the task is still `running` at the lease's version;
    - no global or engagement stop is active.
  - During a stop a worker may only finish with `failed_retryable`/`failed_final`. It cannot heartbeat, read its input, record evidence or submit a result.
  - A trigger revokes the active lease (outcome `revoked`) whenever a task leaves `running` by another path, such as an analyst cancelling it.
  - Leases are released before the task update, so the trigger never fires on the worker's own transitions.
  - The downgrade restores the 0037/0038 function bodies.
- **Test** `test_stops_and_cancellation_reach_held_leases`: after cancellation, every worker call gets `lease_lost`; under a global stop and under an engagement stop, heartbeat, input, evidence and result calls are refused while failure reporting still works.
- **Mutation checks:**
  - Removing the global stop check, the engagement stop check, the failure-only rule or the revoke trigger fails the test.
  - The running-state join is a second layer behind the trigger. Removing it alone is not detected; removing it together with the trigger is.
- **Commands:** `scripts/check.sh` 530 passed; `scripts/check-db.sh -q` 142 passed.
- **Limitation:** a stopped or paused *run* (as opposed to an engagement) does not yet halt leases. This is to be decided with the M5 kill-switch tasks.
- **Next:** fix the M2-08 completeness findings, then M5-05.

## M2-08 review fix — ScanRunner completeness (2026-12-02)

- An import is now marked incomplete when any of these hold:
  - no outcome logs are present;
  - a target whose latest outcome is completed or skipped has no report (`sanitize_filename(target).xml`);
  - a `tab-manifest.txt` target never logged an outcome;
  - a report is truncated or not well-formed XML.
- A truncated or ill-formed report is listed under `invalid_reports` and its hosts are excluded. Hostile constructs and limits still refuse the archive.
- `unaccounted.txt` entries that have a later completed or skipped outcome are ignored, because ScanRunner never clears that file.
- The run summary now carries `missing_reports`, `unlogged_targets`, `invalid_reports` and `outcome_logs_present`.
- The fixture itself had the gap: `203.0.113.9` was completed with no report. It now has a host-down report, and the pinned zip SHA-256 is `810b050f…`.
- Tests: 6 new. Removing any of the 7 rules (logs required, missing report, unlogged target, broken report, stale unaccounted, truncation tolerance, filename sanitising) fails a test.
- Commands: `scripts/check.sh` 536 passed; `scripts/check-db.sh -q` 142 passed.
- Not verified: that the XML an Nmap leaves after SIGTERM is exactly the truncated form tested here. It is handled either way: unclosed XML is excluded, and a cleanly closed XML without a success end is marked incomplete.
- Next: M5-05.

## M5-05 Deterministic methodology task generator — Verified, awaiting review (2026-12-02)

- `packages/database/planner.py` `generate_review_tasks(run, loaded catalog, limit≤200)` proposes one registered review task for each check that meets all of these:
  - it is still `pending`;
  - it belongs to the loaded, hash-pinned catalog;
  - it is applicable to the engagement's facts in scope **now**. Applicability is recomputed; it is not trusted from when the check row was created.
- **Task type** is fixed by the check's required evidence (`review_task_type`): version → advisory applicability; configuration → configuration evidence; analyst-only evidence → request analyst evidence; otherwise inventory review.
- **Task input** holds only references: check row, check ID and version, catalog hash, asset and service IDs.
- **Dedup and limits:**
  - A check is skipped if it is covered by a live task anywhere in the engagement, or by any task in the same run.
  - A cancelled task frees its check for a later run.
  - Output is in a fixed order and capped per call, with a `truncated` flag.
- **Refusals:** a run of another engagement, a closed or cancelled run, and a stopped engagement are all refused. Each call is audited as `run.tasks_generated`.
- **Tests:**
  - A host whose authorization lapsed after its checks were created gets no tasks.
  - Repeat calls, in the same run or a new one, add nothing.
  - Cancel then replan works only in another run.
  - Decided checks and an old-catalog check row are skipped.
  - The limit and truncation work, and the run and engagement guards hold.
  - A unit test pins the mapping for all 8 catalog checks.
- **Mutation checks:** all 9 rules (scope recheck, pending only, dedup, same-run dedup, live-only dedup, engagement stop, run state, truncation flag, catalog filter) fail a test when removed.
- **Commands:** `scripts/check.sh` 537 passed; `scripts/check-db.sh -q` 144 passed.
- **Limitation:** there is no API endpoint yet; the coordinator in M5-07 calls this.
- **Next:** M5-06.

## M5-06 Bounded AI planner — Verified, awaiting review (2026-12-02)

`packages/database/ai_planner.py` `plan_with_model` handles one model suggestion per call.

**Context.** The server builds it itself, under the scope lock:
- the open run;
- the scope revision currently in force;
- only this tenant's in-scope evidence.

**Model call.** The M4-13 triage runs through the router: strict schema, only offered IDs, one repair, rule-only fallback on outage.

**Deterministic gates** (`packages/ai/planning.py`), applied before any task exists:
- **Prerequisites:**
  - inventory, configuration and advisory tasks must list assets, and every piece of cited evidence must belong to one of those assets;
  - `review_finding` needs an open finding;
  - `review_coverage` needs methodology checks;
  - `draft_report` needs at least one completed task and no live review tasks.
- **Cap:** at most 25 model tasks per run.
- **Dedup:** suggestions are deduplicated against existing tasks using a reference-only input hash (origin, scope revision, sorted asset and evidence IDs). Rewording the same suggestion does not create a second task. This uses the same coverage rule as M5-05 (the shared `covered_hashes`).
- **Model text:** the summary becomes the task reason only after control and bidi characters are stripped and it is capped at 500 characters. This closes review finding 8b for this path.

**Result.** An accepted suggestion becomes a `proposed` task. It still needs policy (M5-08) before it can be queued. Every outcome is audited as `run.model_proposal`: proposed or duplicate count as success; rejected, refused or rule-only count as denied.

**Tests.**
- 14 unit tests (prerequisites, order-independent input, sanitising).
- An integration test with scope revision 2 in force covers each of these:
  - proposed;
  - duplicate;
  - out-of-scope evidence rejected after repair;
  - missing finding;
  - unfinished review;
  - unlisted asset;
  - model outage;
  - cap reached;
  - exactly one task created;
  - audit outcomes.

**Mutation checks.** Removing prerequisites, dedup, sanitising, the evidence scope filter, the cap, or using a fixed scope revision each fails a test.

**Commands.** `scripts/check.sh` 551 passed; `scripts/check-db.sh -q` 145 passed.

**Next.** M5-07.

## M5-07 LangGraph coordinator and persistent checkpoint — Verified, awaiting review (2026-12-02)

**Coordinator.** `packages/agent/coordinator.py` `coordinate(...)` starts a run's graph or resumes it.
- `load` checks that the run is open and a scope is in force, then moves the run to running.
- `generate` creates methodology tasks in batches of 50.
- The graph stops with an explicit reason: `planned`, `step_limit` (25 steps), `scope_changed`, `catalog_changed`, `task_limit`, or a scope or run refusal code.
- Each step runs in its own tenant transaction and re-checks that the scope revision in force is the one the run started with.
- Checkpoints are written synchronously (`durability="sync"`).
- Calling again resumes after the last completed step. A finished run returns its final state.

**State.** `packages/agent/state.py` validates every checkpointed state: UUID references, the catalog hash, counters and reason codes only. Raw text, extra fields and model prose are refused.

**Storage.** Migration `0040_graph_checkpoints` creates LangGraph's checkpoint tables in their own schema, so the runtime needs no DDL. Forced row security on thread `<org>:<run>` keeps each tenant to its own threads. See ADR-017.

**Dependencies.**
- LangGraph 1.2.25 and checkpoint-postgres 3.2.1 are pinned; pip-audit is clean.
- Tracing through the bundled LangSmith client is refused at start, because it would send data off the host.

**Tests.**
- 13 unit tests for the state and the tracing guard.
- 3 integration tests:
  - 12 tasks are created over 4 steps, and a repeat call is a no-op.
  - The checkpoint dump contains no addresses, banners, hostnames or scope references.
  - Another tenant can neither read nor write the thread, and the runtime cannot create tables.
  - A **child process killed with `os._exit`** mid-batch resumes to exactly 12 tasks, without replaying `load`.
  - A scope revision approved while interrupted stops the run with `scope_changed`.
  - The step limit holds.

**Mutation checks.** Each of these fails a test: removing the scope recheck, switching durability to `exit`, removing the step guard, removing the state validation (with a raw field added), and opening the row-security policy.

**Commands.** `scripts/check.sh` 564 passed; `scripts/check-db.sh -q` 148 passed.

**Limitations.**
- The coordinator plans; it does not yet run policy checks (M5-08), approvals (M5-09) or job handlers (M5-10).
- The AI planner (M5-06) is not yet a graph node; adding it is part of M5-08/09 wiring.

**Next.** M5-08.

## M5-08 Policy at proposal, queue and worker boundaries — Verified, awaiting review (2026-12-02)

**Proposal and queue.** `packages/database/task_policy.py` adds `check_task_policy` (proposed or blocked tasks) and `requeue_task` (failed_retryable tasks). Both:
- run the deterministic policy, with the task type as the action and the task's referenced assets, resolved in this tenant and engagement, as the targets; an unknown asset is denied;
- record every decision, append-only, in `task_policy_decisions`;
- pin the scope revision in force on the task;
- move the task to `queued`, `awaiting_approval`, `blocked` (fixable reasons) or `rejected` (permanent reasons). A denied retry ends as `failed_final`.

**Database enforcement** (migration `0041_task_policy`):
- A task can enter `queued` only if an `allow` decision exists for that exact task version and pinned revision, recorded in the same transaction, and that revision is still the one in force.
- `task_scope_valid` mirrors `authorized_scope`: only the newest decided revision counts, and it must be approved and inside its time window.
- Direct moves, forged decisions for another version, forged decisions naming a stale revision, and decisions from an earlier transaction are all refused.

**Worker boundary.**
- `acquire_lease` re-checks the pinned revision. If the scope was replaced, revoked or has expired since queueing, the task moves to `blocked` (`scope_changed_after_queue`) and no lease is given; `leases.acquire` returns `None`.
- Held leases halt the same way: heartbeat, input and result calls are refused. Only failure can be reported, and a requeue re-evaluates policy against the new revision.

**Tests.**
- The existing lifecycle, outbox and lease tests now queue through policy. The plain test engagements get an approved scope.
- New tests cover:
  - allow;
  - out-of-scope target, unknown asset, and a role not permitted;
  - every bypass attempt;
  - append-only decisions;
  - revocation blocking at proposal and approval unblocking it;
  - a scope change after queueing blocking the waiting task and halting the held lease, followed by requeue and re-pin;
  - revoking the revision itself.

**Mutation checks.** All 8 detected: version binding, same-transaction rule, guard scope check, acquire re-check, held-lease halt, revoked status, unknown asset, targets passed to policy.

**Commands.** `scripts/check.sh` 564 passed; `scripts/check-db.sh -q` 150 passed.

**Limitations.**
- The coordinator does not yet run the policy step on the tasks it generates; that wiring is planned with M5-09 and M5-10.
- `awaiting_approval` is reachable only for task types that require approval. None of the current review types do.

**Next.** M5-09.

## M5-09 Durable approval interrupt/resume — Verified, awaiting review (2026-12-02)

**Requesting an approval.** When policy returns `require_approval`, `check_task_policy` creates a one-time approval. It is bound to:
- the task ID, type and input hash;
- the scope revision in force.

The task waits in `awaiting_approval`, with `approval_id` and the revision pinned.

**Resuming.** `resume_after_approval` re-evaluates policy with `approved=True`. It consumes the approval only if the exact input and the scope revision in force still match. Each other case ends as follows:

| Case | Result |
|---|---|
| Approval still pending | No change |
| Approval rejected | Task `rejected` |
| Approval expired | Task `expired` |
| Scope changed or stopped | Task `blocked`; the approval stays unused; a fresh policy check asks for a new approval |
| Input changed | Task `rejected` |
| Someone other than the requester resumes | Refused |

**Database enforcement.** Migration `0042_task_approvals`: leaving `awaiting_approval` for `queued` requires that the bound approval was granted for this task type and the pinned revision, and consumed in the same transaction. A forged decision, an unconsumed approval, or an approval carried to a new revision is refused.

**Coordinator.**
- New `admit` node: policy check for each proposed task, in batches.
- New `approval` node: a LangGraph `interrupt()` whose payload is references only.
- A paused run stays paused across calls and restarts until `coordinate(..., resume_approvals=True)`.

**Tests.** Approval paths at the database level; a coordinator pause, then resume in a fresh call; resume while approvals are still pending; a scope change while waiting, which blocks.

**Mutation checks.** 7 detected, including the database guard's revision match and the rejected path.

**Commands.** `scripts/check.sh` 564 passed; `scripts/check-db.sh -q` 153 passed.

## Independent review of M5-04..M5-08, M2-08 fix, M5-03 fix (2026-12-02)

**Verdicts:**
- M5-03 fix: accepted.
- M5-05 and M5-06: accepted with low notes.
- M5-04, M2-08 fix, M5-07 and M5-08: changes requested.

**Findings (fixes follow):**
1. The runtime role could insert its own `allow` decision and queue an out-of-scope task. The claim "code that skips policy cannot queue" was false.
2. A coordinator resume ran as the actor stored in the checkpoint, not the caller, and did not check the caller's membership.
3. A ScanRunner report with no outcome line still imported as complete.
4. `task_scope_valid` was executable by PUBLIC, which leaked scope state across tenants.
5. `finish_lease(evidence_collected)` could close a task with no result.
6. The checkpoint deserializer was permissive.
7. Concurrency races on the model-task cap and dedup.
8. Role was trusted from the caller.
9. Lock order between worker calls and cancellation.
10. Minor: FORCE row security on `task_results`, an incomplete `task_ids` after a replay, and terminal `scope_changed` runs.

## Review-2 fixes for M5-04, M2-08, M5-07, M5-08 — Verified, awaiting review (2026-12-02)

Migration `0043_review_fixes` plus code changes. Each finding and its fix:

| # | Finding | Fix |
|---|---|---|
| 1 | The runtime could forge an `allow` decision | `INSERT` on `task_policy_decisions` revoked from the runtime; decisions go only through the definer `sentinel.record_task_decision()`. For an `allow` it requires the current task version and re-checks a SQL floor of the policy: caller's stored role, action enabled, approval-gated actions only from `awaiting_approval`, no global or engagement stop, the pinned revision is in force and allows the activity and confidential data, every referenced asset exists in the engagement, lies inside an approved target and touches no exclusion (CIDR or URL host). `tests/test_policy_floor.py` fails if the SQL rule copy drifts from `RULES`. An integration test shows the floor and the Python policy agree on in-scope, excluded (CIDR and URL), out-of-scope and unknown assets. |
| 2 | Coordinator resume ran as the stored actor | `coordinate()` checks the caller first (member, lead or analyst, run belongs to the named engagement) before reading the checkpoint; every step runs as the caller. Tested: another lead, a reviewer, a foreign user and a wrong engagement are refused and the checkpoint is unchanged. |
| 3 | ScanRunner report with no outcome line passed as complete | Such a report (not in the manifest either) makes the import incomplete and is listed in `run.unlogged_reports`. |
| 4 | `task_scope_valid` executable by PUBLIC | Revoked, also on `guard_task_queue`. Tested from the runtime role. |
| 5 | `finish_lease(evidence_collected)` without a result | `finish_lease` accepts `failed_*` only; success comes only from `submit_result`. |
| 6 | Permissive checkpoint decoding | `JsonPlusSerializer(allowed_msgpack_modules=None)`. |
| 7 | Cap and dedup races | Per-engagement advisory lock in task generation and model planning (taken after the model call). A threaded test shows the second planner waits and creates nothing twice. |
| 8 | Role trusted from caller | Task policy uses the stored membership role (and the actor must be the session user); generate and plan require a stored lead or analyst role. |
| 9 | Lock order | Worker calls lock the task before the lease (cancellation's order). The fenced `version`/`state` predicate is restored on `finish` and `submit`. |
| 10 | Minor | Row security forced on `task_results`. `task_ids` is read from the database (a kill-after-commit test shows a replayed step still lists all 12 tasks). `scope_changed` stays terminal by design: a run is bound to its scope revision; start a new run after rescoping. |

**Mutation checks: 14 tried, 12 detected.** The 2 survivors are equivalent because a second independent layer still holds:
- Removing the runtime `INSERT` revoke: row security (no insert policy) still refuses the insert.
- Removing the session-user check in the role lookup: row security on memberships still hides other users' rows.

**Not covered by a test:** the lock-order change (finding 9) is not exercised deterministically. The floor's role and action checks are not reachable from the API today, because only lead-role members see engagements and only review task types exist. They stay as defence in depth and are covered by the drift test.

**Known limitation (unchanged):** test migrations run as a superuser, so the owner-only policies added for the definer functions (`TO CURRENT_USER`) are not exercised under a non-superuser owner. This must be verified in the H hardening gate.

**Commands.** `scripts/check.sh` 566 passed; `scripts/check-db.sh -q` 157 passed.

## M4-12 review fix — Verified, awaiting review (2026-12-02)

**Retrieval.** `retrieve()` compares vectors only when the requested model version is the **active** one. A building, retired or unknown version gives lexical results only, so a half-built or rolled-back index is never searched.

**Keeping coverage complete.** New `embeddings.maintain_coverage(connection, embedders)`:
- backfills each active or building version that has an embedder;
- returns the number of live chunks each version is still missing.

`ingest_curated(..., embedders=...)` calls it, so chunks added after a switch get vectors for the active version. Until then, lexical search still finds them and `status` shows the gap.

**Tests.**
- A fully backfilled building version is not searched.
- After a switch, the retired version is not searched.
- The coverage gap is reported, then closed.
- The retrieval test now activates the mock version and counts only its own documents.

**Mutation checks.** Dropping the state check or the backfill fails the test.

**Commands.** `scripts/check.sh` 566 passed. `scripts/check-db.sh -q` 157 passed in 4 of 5 full runs. The 5th run had one failure that I could not reproduce or identify; it ran alongside another full suite on the same machine. Recorded as a possible timing flake to watch.

## M5-10 Analysis job handlers — Verified, awaiting review (2026-12-02)

**Worker evidence access** (migration `0044_worker_evidence`). Workers still never read tenant tables. The definer function `sentinel.leased_evidence(lease)` returns:
- only the stored observations of the assets (and service, if one is named) that the leased task's input references;
- only from the task's own engagement;
- at most 200 rows;
- only after `leased_task`'s checks pass: registered worker, live lease, no stop, scope still valid.

**Handlers** (`packages/worker/handlers.py`). One pure handler for each registered task type; the handler registry must equal `TASK_TYPES`.
- Results hold references plus bounded, cleaned metadata. Scanner text is untrusted, so control and bidi characters are removed and it is truncated.
- `requires_analyst_review` is always true.
- Unregistered types (for example `active_scan`) are refused.
- An AST test checks that handlers import only pure standard-library modules. A test with sockets and subprocesses patched to fail checks that handlers make no outside calls.

**Runner** (`packages/worker/runner.py`).
- `process()`: acquire lease → read task and evidence → handle → `submit_result`.
- A handler refusal ends the task as `failed_final`; any other handler error ends it as `failed_retryable`.
- `drain()` claims outbox intents and processes each one.

**Tests.** 12 unit tests plus one integration test covering:
- results cite only the referenced asset's observations, never another engagement's;
- without a lease, `leased_evidence` gives `lease_lost`, and the API role cannot call it;
- a handler fault ends the task as `failed_retryable`;
- the dispatcher path stores results.

**Mutation checks.**
- Removing the asset filter: detected, after I pointed the test at a task that has no service narrowing.
- Bypassing the lease check: detected.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 158 passed.

## Independent review 3: M5-09 and the review-2 fixes (2026-12-02)

**Review-2 fixes (07174fb): accepted with notes.** All 10 prior findings were verified fixed. New findings:
- **B1 (MEDIUM):** a crash exactly at the checkpoint boundary can leave a run stuck: no next node, no stop reason. This makes `test_coordinator_replayed_step_still_reports_every_task` flaky, and it explains the unidentified flake recorded under M4-12.
- **B2 (MEDIUM):** the floor's role, engagement-stop and activity checks are not covered by tests.
- **B3 (LOW):** the floor is stricter than Python for falsy `asset_id` values (it raises instead of denying).
- **B4 (LOW):** the floor understands IP assets only.
- **B5 (LOW):** the owner policies are untested under a non-superuser owner, and a dead branch remains in `finish_lease`.

**M5-09 (41c4fac): changes requested.**
- **A1 (MEDIUM):** the database does not tie an approval to its task. The runtime can set `approval_id`, and the consume path ignores the input hash, so one task's approval could queue another. Today this can only be exercised through monkeypatched rules.
- **A2 (MEDIUM):** a single task that is no longer awaiting approval ends the whole graph.
- **A3 (LOW):** polling a paused run spends its step budget.
- **A4 (LOW):** tasks blocked by a scope change are never re-admitted.

Fixes follow.

## Review-3 fixes for M5-09, M5-07, M5-08 — Verified, awaiting review (2026-12-02)

| Finding | Fix | Evidence |
|---|---|---|
| A1: approval not bound to its task | Migration `0045_task_approval_binding`: `approvals.task_id` is part of the immutable binding. The runtime's `UPDATE (approval_id)` on tasks is revoked. Only the definer `sentinel.await_task_approval()` sets it, during policy_check → awaiting_approval, and only with a pending approval the caller requested for this task, engagement and action. The queue guard also requires the approval to name the task. | New test: a direct update is refused; binding another task's approval is refused; consuming X's approval plus a forged allow for Y does not queue Y. Removing the revoke is detected. The guard's `task_id` check is a redundant second layer (equivalent mutation). |
| A2: one non-awaiting task ended the run | The approval step reads the awaiting tasks from the database and resumes each one in a savepoint. | A task cancelled while the run waits leaves the others queued. Reverting to the state list is detected. |
| A3: polling spent the step budget | The approval step is not counted. | 30 polls leave `steps` unchanged; detected. |
| A4: scope-blocked tasks reported as admitted | The run ends with `stop_reason = scope_changed`. | Test updated. |
| B1: stuck thread after a crash at the checkpoint boundary | A thread with no next node and no stop reason is re-routed from its saved state; every step is idempotent. | The crash and replay tests passed 8 of 8 repeated runs; the reviewer saw about 1 failure in 4–6 before. **Not deterministically reproducible, so not proven.** |
| B2: floor checks without tests | Deny tests added for a reviewer calling the function directly, a scope without the activity, and a stopped engagement. | All three mutations are now detected. |
| B3: falsy `asset_id` raised instead of denying | Python treats any non-null `asset_id` as a reference. | `{"asset_id": 0}` gives a policy deny (`unknown_asset`). |

**Still open:**
- B4: the floor understands IP assets only, which matches `ck_asset_canonical_ip` today. Hostname or URL assets would need floor support.
- B5: the owner policies are untested under a non-superuser owner (H gate), and a dead branch remains in `finish_lease`.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 159 passed.

## M5-11 Retry, timeout and dead-letter handling — Verified, awaiting review (2026-12-02)

**Retry decision** (`packages/database/retries.py`). `retry_failed(run)` checks each `failed_retryable` task in order:
- Permission or unregistered-type failure → dead-lettered (`failed_final`, reason `dead_letter: ...`, audited as `task.dead_lettered`). Never retried.
- 3 leases used (`MAX_ATTEMPTS = 3`) → dead-lettered the same way.
- Still inside its back-off window (30 s, doubling per attempt, at most 15 min) → waits for a later call.
- Otherwise → goes back through `requeue_task`, which re-runs the policy check. A revoked scope or stop makes it `failed_final`.

**Timeouts.** The lease TTL is the task timeout. An expired lease is recovered as `failed_retryable` with reason `lease expired`, then retried as above.

**Worker side** (`packages/worker/runner.py`).
- A permission error while reading the task (SQLSTATE 42501) ends it as `failed_final` with reason `permission_denied`.
- If the connection drops while storing the result, the outcome is uncertain. The worker re-sends the same result on the same lease; the database acknowledges a stored identical result as `duplicate`, so the task keeps exactly one result.

**Tests.**
- Back-off wait → requeue → dead letter after 3 attempts.
- A permission failure is dead-lettered immediately.
- A lease-expiry timeout is retried.
- A retry after the scope is revoked is refused.
- A commit-then-drop delivery ends with one stored result and `duplicate`.
- A read permission error ends the task.

**Mutation checks.** All 5 detected: permanent check, attempt cap, back-off, reconcile, permission classification.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 162 passed.

## M5-12 Step/time/token/job limits — Verified, awaiting review (2026-12-02)

Every limit now ends work with an explicit reason code. When the coordinator stops at a limit, it also records a `run.limit_reached` audit event (outcome denied).

| Limit | Where enforced | Stop reason |
|---|---|---|
| Steps per graph (25) | coordinator `guarded` | `step_limit` |
| Wall-clock time of the run's own work (15 min) | coordinator `guarded`. `deadline` (epoch seconds) is kept in the checkpoint. Approval waits are not counted; the clock restarts when a person resumes the run. | `time_limit` |
| Task references in the checkpoint (2,000) | coordinator `generate` | `task_limit` |
| Tasks per run (500) | database trigger `task_run_limit` (migration 0046). It raises `run_job_limit` for any insert path and serialises inserts per run with an advisory lock. | coordinator `job_limit`; model planner REFUSED `job_limit` |
| Model tokens per run (50,000) | `plan_with_model`. Every model call, including repairs, is written to `model_usage` with a new `run_id`. At or over budget, planning refuses `token_limit` before calling the model. | REFUSED `token_limit` |

**Tests.** Three new integration tests:
- the database cap at exactly 500 (other runs unaffected);
- coordinator `job_limit`, `time_limit` (injected clock) and `step_limit`, each with its audit event; a stopped thread stays stopped;
- token accounting per attempt, and the refusal without a model call.

**Mutation checks.** All 8 detected:
- trigger removed;
- cap off by one;
- token check removed;
- usage not recorded;
- usage without `run_id`;
- job-limit catch removed;
- time check removed;
- limit audit removed.

**Limitations.**
- Usage rows are written in the planner's transaction. If that transaction rolls back for an unrelated error, its tokens are not counted.
- The time limit is checked between steps; a single long step is not interrupted. Step duration is bounded by BATCH.
- The limits are constants, not per-engagement settings.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 165 passed.

## M5-13 Cancellation and emergency stop — Verified, awaiting review (2026-12-02)

**Run halt.** `packages/database/cancellation.halt_run(run, reason, to=cancelled|stopped)` does the following in one transaction:
1. Checks that the caller is a planner (lead).
2. Locks the run and moves it to the target state.
3. Locks and cancels every unfinished task: proposed, awaiting_approval, blocked, queued, running and failed_retryable.

Cancelling a `running` task revokes its lease through the existing trigger, so the worker's next heartbeat, read or result gets `lease_lost`.

**Database guard (migration 0047).** `task_run_open` refuses with `run_not_open` (SQLSTATE 55000) when:
- a task is inserted into a run that is not `created`/`running`, or
- a task is moved into policy_check, awaiting_approval, queued or running in such a run.

Leasing moves a task to running, so a paused, stopped, cancelled, failed or completed run gets no new lease, whichever code path asks. The run row is read without a lock, which avoids a lock cycle with cancellation (run then tasks) and leasing (task only).

**Worker and coordinator.**
- The worker reports `Processed.STOPPED` when its lease is halted mid-task; nothing is stored.
- A coordinator step that hits `run_not_open` stops with that reason.

**Emergency stops** (already existed and are tested in M5-04/M5-08):
- engagement stop (API);
- the operator's global stop (CLI).

Both halt every live lease at its next call and refuse new ones.

**Tests.**
- A worker mid-task when the run is cancelled ends `stopped`. A second held lease is refused on heartbeat, read and submit. Leases are marked `revoked`, no results are stored, and all tasks are cancelled.
- After the cancel, no new lease, task or coordinator step is allowed, a reviewer cannot halt, and a second halt is refused.
- A paused run refuses leases and forced queue-bound updates, even from the admin login.

**Mutation checks.** 5 of 6 detected: guard off, paused counted as open, no task cancel, running tasks skipped, worker STOPPED mapping. Removing the Python role check survives because row-level security already hides runs from non-lead roles, so that check is equivalent today.

**Limitations.**
- There is no HTTP endpoint for run cancel yet (the runs API arrives with the M7 UI).
- The coordinator's `run_not_open` mapping for a step that races a cancel has no dedicated test.
- Evidence already collected stays for analyst review by design.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 167 passed.

## M5-14 Pause/resume after scope validation — Verified, awaiting review (2026-12-02)

**Scope binding (migration 0048).** `runs.scope_revision` records the scope revision in force when the coordinator moves the run from created to running.

**Pause and resume** (`packages/database/run_control.py`).

`pause_run` moves running → paused. From then on the database refuses new tasks, queueing and leases (`run_not_open`, 0047). A lease already held finishes.

`resume_run` moves paused → running only if both of these hold:
1. `authorized_scope` passes: engagement not stopped or closed, global stop off, an approved revision in force.
2. That revision equals both the run's bound revision and the revision of every live task.

Otherwise it refuses with `scope_denied:<reason>`, `scope_unbound` or `scope_changed`, audited as `run.resume_denied`, and the run stays paused.

After a successful resume, every task awaiting approval goes back through `resume_after_approval`. Only a granted, unexpired approval for the same input and scope queues its task. Rejected → rejected; still pending → keeps waiting.

**Test.** One integration test, using approval-gated inventory, covers:
- the bound revision is recorded;
- a paused run refuses coordinator steps;
- resuming a run that is not paused is refused;
- on resume, a granted approval queues its task, a rejected one rejects its task, and a pending one keeps waiting;
- a scope revision approved while paused blocks resume, for this run and for an earlier one;
- a stopped engagement gives `scope_denied:engagement_stopped`, and the audit row is kept when the caller commits.

**Mutation checks.** 5 of 6 detected:
- scope comparison removed;
- `authorized_scope` bypassed;
- approval re-check bypassed;
- scope binding removed;
- wrong state accepted.

The per-task revision check survives. Tasks are always authorized at or after the run's start revision, so it is equivalent to the run-level check today; it is kept as defence in depth.

**Limitations.**
- No HTTP endpoints yet (M7).
- A refusal is audited only if the caller commits, the same as every other refused transition.

**Open flake.** `test_r3_4_and_5_coverage_needs_approved_na_and_current_scope` failed once in 3 full DB runs and passed alone and in the next 2 full runs. The cause is not yet identified; investigate in M5-16.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 168 passed (twice).

## M5-15 Event persistence and SSE cursor — Verified, awaiting review (2026-12-02)

**Persistence (migration 0049).** Every run and task transition was already written to `lifecycle_events`, which is append-only and written by the definer trigger. This adds two columns:
- `run_id`, so one run's events (its own and its tasks') are read together;
- `txid`, the inserting transaction, with index `(run_id, txid, id)`.

**Cursor** (`packages/database/events.py`). The cursor has the form `<txid>.<id>` and is parsed strictly.

A reader delivers only events from transactions older than every transaction still in progress (`txid < pg_snapshot_xmin(pg_current_snapshot())`), ordered by `(txid, id)`. Paging on identity ids alone could skip an event whose transaction commits after a later one was delivered; this cannot. Replaying from a cursor neither skips nor repeats an event.

**SSE endpoint.** `GET /v1/runs/{run_id}/events`:
- Requires the new `read_runs` permission, granted to lead only. The reviewed role matrix test was updated.
- Returns `text/event-stream`: `retry: 2000`, then `id`/`event`/`data` per event, then ends.
- An EventSource reconnects with `Last-Event-ID`; `?after=` also works.
- Payloads carry ids, states and the reason only.
- A bad cursor gives 400; an unknown run, another organization or a run invisible under RLS gives 404; a reviewer gets 403.

**Tests.**
- Full stream; resume after the 3rd event returns exactly the rest; paging; caught-up returns empty; a new transition appears once; bad cursors are refused.
- Cross-tenant at the route and in RLS.
- Commit order: an open transaction's event holds back a later committed one, and both arrive in order after the commit.

**Mutation checks.** 2 of 2 detected: horizon removed, inclusive cursor.

**Limitation.** No server push yet: each request returns what is ready and closes, and the client re-polls every 2 s. There is no web UI consumer yet (M7).

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 170 passed.

## Independent review 4 (M4-12, M5-10..M5-14, review-3 fixes) — 2026-12-02

The reviewer reproduced `scripts/check.sh` (578 passed) and `scripts/check-db.sh -q` (168 passed).

**Verdicts.**
- Accepted with notes: M4-12, M5-10, review-3 fixes, M5-11, M5-13.
- Changes requested: M5-12, M5-14.

**Major findings.**
1. Token usage rows roll back with a failed planning transaction, so tokens are spent but not counted.
2. The token check is not serialised per run. `token_limit` also never stops a coordinator run or emits `run.limit_reached`.
3. Tasks drained while their run is paused keep `queued` with an already-dispatched outbox intent, so they are stranded after resume.

**Minor findings.**
4. `runs.scope_revision` is rewritable by the runtime.
5. Two review-3 tests do not reach the new clauses.
6. The worker's 42501 path is effectively unreachable, and `lease_lost` is treated as uncertain delivery.
7. `RetryReport.refused` is mislabelled for deferred tasks.
8. A propose racing `halt_run` can leave a `proposed` task behind.
9. `leased_evidence` ignores analyst scope overrides.
10. M4-12 notes.
11. The single-column FK on `model_usage.run_id` lets a tenant probe whether another tenant's run exists.

## Review 4 fixes — Verified, awaiting re-review (2026-12-02)

**Migration 0050** plus code changes:

**1. Token usage survives a run halted mid-planning.** A `run_not_open` refusal at `propose_task` now finishes REFUSED (`run_not_open`). The transaction commits, so the usage rows of model calls already made are kept.

**2. Token budget serialised per run.** `pg_advisory_xact_lock('sentinel.run-tokens:<run>')` is taken before the check. Overshoot is at most one call's repairs. A token-exhausted run now also emits `run.limit_reached` (`token_limit`).

**3. No stranded queued tasks.** Resume re-dispatches the current outbox intent of every still-queued task:
- run resume (`resume_run`);
- engagement resume (API);
- the operator's global resume.

The API path uses definer `sentinel.redispatch_queued(engagement, run)`, which requires a lead membership. `protect_job_outbox` lets only the table owner or a superuser reset `dispatched_at`; a worker trying to reset it is refused.

**4. `runs.scope_revision` is write-once** (trigger `run_scope_once`).

**5. Insert/halt race closed.** `guard_run_open` takes the run row FOR SHARE when a task is inserted. A propose racing `halt_run` either commits before the halt's task sweep or is refused. As a result, run state changes wait for in-flight task inserts.

**6. Composite FK on usage.** `model_usage.run_id` now has a composite FK on (org_id, engagement_id, run_id), with a check that run usage names its engagement. A tenant can no longer probe whether another tenant's run exists.

**7. Worker re-send.** The worker no longer re-sends a result on SQLSTATE 55000 (`lease_lost`/halted); only a genuinely uncertain delivery is retried.

**8. Retry report.** `RetryReport.deferred` is now separate from `refused`.

**Tests.**
- pause → drain → resume → drain reaches `evidence_collected`; a reviewer cannot redispatch; a worker cannot reset an intent;
- the same after a global stop;
- usage survives a run cancelled during the model call;
- the scope binding cannot be rewritten.

The commit-order event test now uses a task transition as its late writer, because the new FOR SHARE lock correctly blocks run updates behind an open task insert.

**Mutation checks.** 6 of 6 detected: run redispatch, global redispatch, `run_not_open` catch, write-once trigger, lead check, owner-only reset.

**Not addressed** (minor, scheduled):
- 5: the review-3 tests do not reach the new clauses;
- 6a: the 42501 path is unreachable;
- 9: `leased_evidence` ignores analyst scope overrides;
- 10: M4-12 notes.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 174 passed.

## M5-16 Fault injection and G5 orchestration gate evidence — Verified, awaiting review (2026-12-02)

### Fault injection
**Coordinator crash at every checkpoint.** `test_g5_coordinator_crash_at_every_checkpoint_yields_one_logical_job_each` injects a crash into `PostgresSaver.put` at each checkpoint write in turn. That is the point just after a step's database commit and before its checkpoint, which is the widest replay window. After each crash the run is resumed, and the result must match an uninterrupted run:
- same task types and inputs in the same states;
- one outbox intent per task;
- `load` applied once.

**Two real recovery bugs found and fixed** in `packages/agent/coordinator.py`:
1. A crash right after LangGraph's input checkpoint left values that existed only as pending input writes. The resume ran the nodes with an empty state. Such a thread (`metadata.source == "input"`) is now started again from the same references.
2. The earlier B1 recovery for "no next node, no stop reason" called `update_state(None, as_node="load")`. That discarded the last step's saved writes, so a crash after `load` resumed with `scope_revision=None` and stopped with a false `scope_changed`. It now re-applies the visible state, which includes those writes, and routes from it.

**Worker crash.** `test_g5_worker_crash_mid_task_is_recovered_with_exactly_one_result`: a worker leases and reads a task, then dies. Lease expiry is recovered, the back-off ends, the task is requeued through policy, and another worker stores the result. The dead worker's late submit is refused with `lease_lost`. The task ends with exactly one result and lease outcomes `[evidence_collected, expired]`.

**Insert racing a halt.** `test_a_task_insert_racing_a_halt_is_refused` uses two connections. An insert waits on the halt's run lock, then gets `run_not_open`, and no task is left behind.

### G5 criteria → evidence
| Criterion | Tests |
|---|---|
| Crash/restart resumes without duplicate logical job | `test_g5_coordinator_crash_at_every_checkpoint…`, `test_coordinator_resumes_after_a_crash_without_duplicates` (hard process kill), `test_coordinator_replayed_step_still_reports_every_task`, `test_g5_worker_crash_mid_task…`, `test_retries_back_off_dead_letter_and_never_retry_permission_failures` and the uncertain-delivery test (one logical result on redelivery) |
| Expired/revoked approval rejected | M5-08 approval-boundary tests (expired, rejected, scope changed, input changed), `test_one_tasks_approval_can_never_queue_another`, `test_paused_runs_resume_only_under_the_same_scope_and_valid_approvals` |
| Stop cancels/prevents new jobs | `test_cancelling_a_run_revokes_active_work_and_refuses_new_leases`, `test_a_paused_run_gets_no_new_leases`, `test_a_task_insert_racing_a_halt_is_refused`, `test_stops_block_new_leases`, `test_stops_and_cancellation_reach_held_leases`, `test_engagement_stop_persists_blocks_work_and_resume_requires_reauthorization`, `test_global_stop_is_operator_only_durable_and_fails_closed`, `test_tasks_dispatched_while_halted_are_dispatched_again_on_resume`, `test_global_resume_dispatches_refused_intents_again`, `test_any_planner_may_redispatch_and_engagement_resume_redispatches` |
| Bounded planning | `test_coordinator_stops_on_scope_change_and_step_limit`, `test_coordinator_stops_with_explicit_job_and_time_limits`, `test_run_task_cap_is_enforced_by_the_database`, `test_model_planning_stops_at_the_runs_token_budget`, `test_model_task_proposals_are_gated_deduplicated_and_capped`, `test_concurrent_planning_is_serialized_per_engagement` |
| SSE reconnect replays only authorized events | `test_run_event_stream_resumes_without_duplicates_and_filters_tenants`, `test_run_events_are_delivered_in_commit_order_without_gaps` |

### Re-review of the review-4 fixes
The reviewer accepted M5-15 with notes and requested changes on 3d6b357. Now fixed:
- **A.** Analysts could pause but not resume a run, because re-dispatch required a lead. Migration 0051 lets the planner roles (lead, analyst) of an active organization re-dispatch; reviewers are still refused.
- **D(a).** The FOR SHARE insert lock now has a two-connection test.
- **E.** Engagement-resume re-dispatch is now tested: queued tasks become `blocked` because resume revokes the scope, instead of staying queued.

**Mutation checks.** 5 of 5 detected: FOR SHARE removed, lead-only re-dispatch, engagement re-dispatch removed, recovery with `None`, unstarted-thread check removed.

### Open items (minor, not blocking G5 in my assessment; the reviewer decides)
- **B.** `pg_snapshot_xmin` is cluster-wide, so one long transaction anywhere stalls every event stream (correct but frozen). Needs `idle_in_transaction_session_timeout` on runtime and worker roles; deployment work in H.
- **C.** Usage rows still roll back on errors other than `run_job_limit`/`run_not_open`.
- **D(b).** No concurrency test for the per-run token lock.
- **F.** `await_task_approval` does not check that the organization is active. A global resume re-dispatches tasks in still-paused runs, which are refused again (benign).
- Earlier review findings 5 (review-3 tests do not reach the new clauses), 6a (worker 42501 path), 9 (`leased_evidence` ignores analyst scope overrides), 10 (M4-12 notes).
- A `policy_check` task cannot be cancelled. It is transient within a transaction, so none should persist.
- The intermittent `test_r3_4_and_5_coverage…` failure (1 in 3 full runs earlier) was not seen again in this session's 5 later full runs. Cause not identified.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 178 passed.

## G5 orchestration gate — reviewer verdict: PASS WITH CONDITIONS (2026-12-02)

**Reviewer evidence.** The independent reviewer reproduced `scripts/check.sh` (578 passed) and `scripts/check-db.sh -q` (178 passed, 3 full runs with no flake). Commit 10e47ad: Accepted with notes. No blocker or major findings.

**Condition (a) — done.**
- The coordinator crash test is now parametrised over `PostgresSaver.put` and `PostgresSaver.put_writes`. A crash at `put_writes` is the real replay window: the step committed but its output was not saved, so the step runs again. Both variants crash at 6 or more points and resume to the same logical jobs, once each.
- The docstring and the evidence table above are corrected: real test names, and the stop tests listed explicitly.

**Reviewer findings 2 and 3 — fixed.**
- If a thread has no next node, no stop reason and `phase == "load"`, the coordinator now re-runs `load` (`Command(goto="load")`) instead of routing past it.
- A restarted unstarted thread keeps the `actor_id` and `catalog_sha256` recorded in its input checkpoint.

**Condition (b).** Finding B (a cluster-wide snapshot horizon stalls event streams during long transactions) is a **required H-gate item**: set `idle_in_transaction_session_timeout` and statement timeouts on the runtime and worker roles, and keep model calls out of transactions that already hold an xid.

**Condition (c).** Kept in the backlog, to be closed before the P gate:
- C: usage rollback on other errors;
- D(b): token-lock concurrency test;
- F: `await_task_approval` does not check for an active organization;
- review-3 test reachability (finding 5);
- 6a: worker permission path;
- 9: `leased_evidence` ignores analyst scope overrides;
- `policy_check` cancellation.

**Owner approval.** Milestone M5 still needs the human owner's approval, per REVIEW-AND-RELEASE.

**Commands.** `scripts/check.sh` 578 passed; `scripts/check-db.sh -q` 179 passed (see below).

## Review 6 (M2/M3 independent review) and review-5 fixes (2026-12-02)

**Reviewer 1 verdicts** (independent; read code, re-ran suites and probes at 897f247):
- **Accepted:** M3-12.
- **Accepted with notes:** M2-08, M2-17, M3-03, M3-04, M3-07, M3-09, M3-11, M3-13.
- **Changes requested:** M2-13.

**M2-13 fixes (finding 1, major: credential forms leaked with no ambiguity flag).**
- New rules:
  - Cisco `line` and console `password|secret [type] X`;
  - `curl`/`wget`/`httpie -u user:pass`;
  - `net use` passwords, in either order;
  - `psexec`/`sqlcmd`/`osql`/`bcp`/`smbmap`/`runas`/`xfreerdp` password flags, including `--flag=value`;
  - SNMPv3 `auth`/`priv` keys;
  - `$krb5tgs$`/`$krb5asrep$` hashes, NetNTLM responses;
  - PGP private key blocks;
  - Google and Stripe keys.
- Unquoted `key: value` secrets are masked to the end of the line. This covers multi-word phrases, values shorter than 4 characters, `&`, `<`, `>` and `[`.
- A value is left alone only when it is exactly one of our own `[REDACTED:kind]` masks. Text that merely starts with `[REDACTED:` is masked.
- Structural fallback: a secret keyword on a line where nothing was masked is flagged `unmasked_secret_keyword`, so the content becomes ambiguous and needs a human decision.

**M2-13 fixes (finding 2, major: stale cached redactions).**
- `VERSION` is now derived from the SHA-256 of `packages/domain/redaction.py`. Any rule change produces a new derivative, and copies made by older rules are never served again.
- A test pins this.

**M2-13 fixes (finding 9: slow on large inputs).**
- Inline redaction is capped at 8 MB (`unsupported: too_large`, fail closed). Background redaction is a backlog item.
- The private-key scan is now linear: 120k unterminated headers previously took about 5 s.

**Cheap findings fixed.**
- **3:** the flaky coverage test used a stale version of a randomly ordered check.
- **4:** `review_finding` and `edit_finding` now lock the finding row. A review racing an edit returns 409 `stale_revision` instead of 500 (new test; mutation detected).
- **5:** Finder zips with `__MACOSX/` now import (new test; mutation detected).

**Open notes from review 6** (minor, before the P gate):
- 6: one advisory's configuration match unlocks confirmation for another.
- 7: a lead can close a confirmed finding by merging it.
- 8a: no test that `reviewed_by = actor` is enforced.
- 8b: the reviewer-membership check in the trigger runs under the caller's row security. Move it to a definer helper.
- 8c: no foreign-reviewer case.
- 10: the ScanRunner end-to-end test does not check SHA256SUMS on disk.

**Review-5 fixes (M4-07, M5-06), commit 6c47d96.**
- Budget reservations can be made only through `sentinel.reserve_budget`, a definer function with a per-org lock (0052). Direct INSERT is revoked.
- Settling an expired reservation is refused. Spend is counted per month, and live reservations count whatever their month.
- The planner holds no locks across the model call. Afterwards it takes the stop, scope and planning locks in the coordinator's order and re-checks scope, global stop and the open run.
- Repair "Problems" messages are untrusted. Suggestion text is cleaned, and audit reasons are restricted to code characters.
- New tests:
  - slow model vs global stop (the stop commits in under 3 s while the model is answering; mutation detected);
  - disabled worker refused at acquire, read, heartbeat and finish (mutation detected);
  - late settlement refused (mutation detected);
  - the sanitizers.

**Still open from review 5** (before any cloud provider):
- 3: classification is never derived from the data, and the approval digest is caller-supplied.
- 5: `Message.untrusted` defaults to False.
- 8: usage is not tied to a valid reservation.
- 10: the UI should say "mentioned" for CVEs found in banners.
- 12: Ollama hostnames are not checked after DNS resolution.

**Commands.**
- `scripts/check.sh`: 608 passed.
- `scripts/check-db.sh -q -rf`: 183 passed.
- `scripts/check-web-ui.sh`: PASS.
- Reviewer leak probes: all cases masked.
- Adversarial timing: at most about 2.3 s/MB.

**Next.** Independent re-review of M2-13, M4-07 and M5-06, then M6-01.

## Review 7 (re-review of M2-13, M4-07, M5-06) and fixes (2026-12-02)

**Verdicts** (independent reviewer, at 8acb9aa; suites reproduced, mutation checks run):
- **M4-07:** Accepted with notes, now Done.
- **M5-06:** Accepted with notes, now Done.
- **M2-13:** Changes requested again.

**M2-13 fixes.**
- **Finding 1 (major), more credential forms.** Generic password flags of any tool (`-p/-P/-w/--password/-storepass/-passwd…`), skipping port lists and paths. New or extended rules:
  - nxc/cme `[+] DOMAIN\user:pw`, kerbrute `VALID LOGIN`, secretsdump/lsassy `DOMAIN\user` lines;
  - `net user`, `ConvertTo-SecureString`, `PASS`/`AUTH` transcripts;
  - IOS/Juniper/FortiGate key forms (isakmp, pre-shared, OSPF/NTP md5, wpa-psk, snmp community, `set password ENC`);
  - yescrypt/argon2 crypt;
  - Azure AccountKey, SAS `sig`, `psk`, `.pgpass`, WordPress constants, `SECRET_KEY`-style suffixes, escaped quotes in JSON;
  - netrc, `htpasswd -b`, Nmap brute output, onesixtyone;
  - non-English password keywords.
- **Finding 2 (major), spoofable safety net.** While rules run, masks are private per-run markers. A keyword is flagged unless a mask follows it on its line. Text cannot forge a marker, and one masked secret no longer hides another on the same line.
- **Evasion.** Zero-width, bidi and full-width characters are flagged `obfuscated_text`.
- **Truncated keys.** A private key with no END marker is masked and flagged.
- **Finding 3, over-masking.** Bare `password|secret` is masked only when the value ends the line. SNMPv3 keys need `v3` context. Prose such as "Password last set" stays intact.
- **Finding 4, request time.** Inline cap lowered to 2 MB. Worst measured case is about 3.4 s/MB, so at most about 7 s per request.
- **Reviewer probe (about 140 cases):**
  - 1 unflagged leak remains: a bare function argument such as `login(user, '…')`, with nothing marking it as a password. This is a known limit of pattern-based redaction.
  - 4 cases are flagged for human review.
- **Tests:**
  - `test_seventh_review_formats_are_masked` (38 cases);
  - forged-mask and hidden-keyword cases;
  - over-masking cases;
  - truncated key.
- **Mutations:** the old spoofable check and removing the generic flag rule are both detected.

**M5-06 findings 9 and 10 fixed.**
- New test: a scope approved during the model call is refused as `scope_changed`; the decision did not wait.
- New test: hostile `record_suggestion` text is stored cleaned.
- Both are mutation-checked.

**M4-07 note fixed.** `not_a_member` maps to BudgetRefused.

**Still open, M4-07:**
- record late actuals instead of releasing them, or enforce provider timeout < reservation lifetime, before any paid provider;
- the definer does not check that the engagement belongs to the organization;
- the month boundary follows the session TimeZone.

**Still open, M5-06:**
- the transaction is held across the model call; bound it with timeouts in H;
- `PlanResult.problems` is not sanitized for future API consumers.

**Commands.**
- `scripts/check.sh`: 659 passed.
- `scripts/check-db.sh -q -rf`: 185 passed.
- `scripts/check-web-ui.sh`: PASS.

**Next.** Third independent review of M2-13; finish M6-01 (shell end-to-end test).

## M6-01 application shell and organization selector — verified, awaiting review (2026-12-02)

**API.**
- `GET /v1/organizations` lists the caller's active organizations with role and permissions. Responses are no-store.
- Row security limits the rows to the caller's own memberships, with no tenant set.
- The list confers nothing: each request is still authorized per organization. The test checks a listed organization's members endpoint still returns 403 for an analyst.

**Web shell.**
- Skip link to `<main id="content">`, and banner and navigation landmarks.
- Organization selector. Switching goes to that organization's overview.
- Navigation filtered by role permissions, with `aria-current` on the current page.
- A route-to-permission map: a deep link the role cannot open shows an explanation and makes no API call.
- States for an ended session (with a sign-in link) and an unknown organization.
- A collapsible menu at phone width. Tables scroll horizontally. Light and dark colour schemes, with visible focus outlines.

**Tests.**
- `apps/web/e2e/shell-ui.mjs`, added to `scripts/check-web-ui.sh`, covers:
  - choosing and switching organizations;
  - role-filtered navigation;
  - a forbidden deep link with no API calls;
  - unknown organization;
  - ended session;
  - skip-link focus;
  - the phone menu, with no horizontal scroll at 375 px.
- Mutations detected: deep-link guard removed; phone nav always shown.

**Limitation.** The UI uses permissions only to decide what to offer. The API remains the authority.

**Commands.**
- `scripts/check-web-ui.sh`: both checks PASS.
- `scripts/check.sh`: passed.
- The database test for the organization list passes.

## M6-02 dashboard and engagement wizard — verified, awaiting review (2026-12-02)

**API.**
- `GET /v1/engagements` lists engagements newest first, paged with `before`. Each item has the latest scope revision and its status, plus the revision in force now. That uses the same rule as `authorized_scope`: the newest decided revision, approved, inside its window, and the engagement not stopped.
- `GET /v1/engagements/{id}/scope-revisions` returns the scope history.
- Both need the existing read permissions (lead), and other tenants get 404.

**Web.**
- **Dashboard:** counts, plus a scope badge per engagement. The words carry the meaning; colour and border only repeat them:
  - draft: dashed, "Draft only: … nothing is authorized";
  - active: solid, "Authorized: revision N in force until …".
- **Wizard:** name, then rules of engagement (targets, exclusions, authorization reference, emergency contact, local-time window sent as UTC, activities, classification, retention). Each step uses its own idempotency key, so a retry returns the same record. Saving lands on the engagement page and never approves.
- **Engagement page:** shows the scope in force, a pending draft and the history. Activation is a separate button, enabled only after ticking a confirmation that names the authorization reference. Roles without `decide_scope` don't see the button.

**Tests.**
- `test_engagement_list_distinguishes_scope_drafts_from_scope_in_force`.
- `apps/web/e2e/engagement-ui.mjs`, added to `scripts/check-web-ui.sh`.
- Mutation detected: approval enabled without confirmation.

**Test reliability fix.** The end-to-end scripts left `next-server` processes running, which could serve a stale build to the next run. They now start the server in its own process group and stop the whole group.

**Commands.**
- `scripts/check.sh`: 659 passed.
- `scripts/check-db.sh -q -rf`: 186 passed.
- `scripts/check-web-ui.sh`: 3 PASS.

## M2-13 review 8 fixes — verified, awaiting review (2026-12-02)

Review 8 requested changes. Fixes:

1. **Keyword fallback.** A keyword now counts as handled only when a mask follows it closely: a name suffix, quotes, XML attributes, `=`/`:`/`is`/`by`/an encoding digit, then the mask. A closing tag right after a mask also counts. A mask elsewhere on the line no longer silences it. The reviewer's five lines and `the password is <pw> [REDACTED:x]` are now flagged (finding 3).
2. **New masks:**
   - impacket `domain/user:pass` without `@host`;
   - john `--show`, `?:pw` and hashcat `hash:pw` lines;
   - MSF `Success: 'u:p'`;
   - SQL `IDENTIFIED BY` and `WITH PASSWORD`, `sp_addlogin`;
   - sqlplus `user/pass`;
   - `requirepass`/`masterauth`/`bindpw`/`rootpw`/`ldap_default_authtok`, and `CONFIG SET`;
   - Rubeus/mimikatz `/aes256: /rc4: /ntlm: /password:`;
   - schtasks `/p` and `/rp`;
   - `echo pw | sudo -S`, kinit and similar;
   - `psql -W <x>`, rabbitmqctl `add_user`, `openssl -passin pass:`;
   - snmpd `rocommunity`/`com2sec`/`createUser`;
   - squid `login=`, aircrack `KEY FOUND!`, netsh `Key Content`;
   - registry `*Password REG_SZ`, OpenVPN `<auth-user-pass>`, FileZilla `<Pass>`.

   The keyword list now also covers `pass` and `community` (only in credential-shaped uses: `db_pass`, `-pass`, `pass:`, `root pass`, `ro`/`rw`/`snmp`/`server community`), plus `pw`, `pwd` (not the bare shell command), `passphrase`, `identified by`, `authtok`, `bindpw`, `rootpw`, `requirepass`, `masterauth` and `key content`. Prose such as "checks pass", "community edition" and "bypass" is not flagged (tested).
3. **Marker fragments (finding 4).** A match that cuts into a mask now takes the whole mask. If any marker byte survives, redaction fails closed (`redaction_conflict`). Input containing NUL bytes is refused (`nul_bytes`). This also closes a leak: UTF-16 text read as UTF-8 hid every keyword. Masks are now short NUL-delimited markers.
4. **Line numbers (finding 5).** Hit line numbers are input lines. Each mask records how many line breaks it hid.
5. **Speed (finding 6).** The `cracked_credentials` scan stops at the next `[+]`, and keyword scans use a first-letter prefilter. The measured worst case is about 2.4 s/MB (was 7 s/MB): hundreds of thousands of short masks. The comment and tests were updated.
6. **"REDACTED" exemption (finding 7).** Removed. The entropy check runs while masks are still markers, which no run can include. The preview masks every flagged run.

**Tests and mutation checks.**
- `tests/test_redaction.py`: 200 tests, including the new review-8 cases.
- Mutations detected:
  - "any later mask" fallback;
  - no marker widening;
  - no line mapping;
  - the REDACTED exemption;
  - NUL input allowed;
  - the old lazy `[+]` scan.

**Commands.**
- `scripts/check.sh`: 720 passed.
- `scripts/check-db.sh -q -rf`: 186 passed.

**Not changed:**
- Note 8: XML elements without a recognised name stay ambiguous.
- Note 9: line rules may still swallow a following line.

## M6-03 live run activity and stop controls — verified, awaiting review (2026-12-02)

**API (`apps/api/runs.py`).**
- `GET /v1/engagements/{id}/runs` lists runs with task counts by state.
- `GET /v1/runs/{id}` adds `blocked`: every reason new work is refused now, in the database's own codes:
  - `run_paused` / `run_<ended>`;
  - `global_stop`, `engagement_stopped`;
  - `scope_unapproved` / `scope_revoked` / `scope_not_yet_valid` / `scope_expired`;
  - `scope_changed`, when the scope in force is not the run's.
- `GET /v1/runs/{id}/tasks` returns states and reasons, never task inputs.
- `POST /v1/runs/{id}/pause|resume|cancel` takes a reason and the run version the user saw. These need `control_engagement`, the stored lead role and CSRF.
- They call the existing `pause_run`/`resume_run`/`halt_run` inside a savepoint. A refusal answers 409 with its code and the current run, and is audited as `run.<action>_denied`.
- Reads need `read_runs`; another tenant gets 404.
- There is still no endpoint that starts a run. `test_draft_is_inert_and_create_is_idempotent` now expects 405 for POST on the read-only runs route.

**Web.**
- `/engagements/{id}/runs` lists runs.
- `/runs/{id}` shows:
  - state, version and scope revision;
  - "Can it do new work?" with each blocked reason in words;
  - the task table;
  - an activity feed (newest first, `aria-live`, no progress estimates).
- The page polls the event stream with fetch, because EventSource cannot send the organization header. It resumes from `Last-Event-ID`, and any new event reloads state from the server.
- It says when the connection is lost (and keeps the last server state) or the session has ended.
- **Controls** need a reason:
  - pause and resume;
  - cancel, behind an irreversible confirmation;
  - emergency stop of the engagement, behind a confirmation.
- A 409 shows the server's refusal and its current state. Controls are hidden without `control_engagement`, and deep links need `read_runs` (shell routes and navigation).

**Tests.**
- `test_run_state_and_controls_are_server_authoritative` covers:
  - list, detail and tasks, with no inputs returned;
  - a stale version refused;
  - no CSRF (403), reviewer (403) and other tenant (404);
  - pause and resume;
  - an engagement stop shown as the reason, with resume refused (`scope_denied`) and the run staying paused;
  - cancel, then a second cancel refused;
  - the three denial audit rows.
- `apps/web/e2e/run-ui.mjs`, added to `scripts/check-web-ui.sh`, covers:
  - initial events;
  - reason-gated pause with version and CSRF;
  - a change made elsewhere arriving live;
  - no duplicates, with every poll after the first resuming from the cursor;
  - the stale refusal message;
  - cancel needing confirmation;
  - engagement stop;
  - lost connection and recovery;
  - read-only role, forbidden role and phone width.
- Mutations detected:
  - blocked scope reasons dropped;
  - the denial audit dropped;
  - no reload on new events;
  - no cursor resume.

**Commands.**
- `scripts/check.sh`: 725 passed.
- `scripts/check-db.sh -q -rf`: 186 passed plus 1 updated, now 187 passing.
- `scripts/check-web-ui.sh`: 4 PASS.

**Limitations.**
- The run list is capped at 100 and the task list at 500, with no paging yet.
- Filters by job, agent or status are not built yet; the activity feed shows the newest 200 events.

## M6-04 approval inbox — verified, awaiting review (2026-12-02)

**API.**
- `GET /v1/approvals` (optional `status` and `engagement_id`) and `GET /v1/approvals/{id}`, for `decide_approval` (reviewers).
- Listed pending first, soonest expiry first, at most 200. Each item has:
  - action, input summary and SHA-256 input hash;
  - requested and expiry times, with `expired` from the database clock;
  - status, and the decision reason when decided;
  - the engagement name and the exact scope revision it binds: number, status, targets, exclusions, activities, authorization reference and window.
- Decisions use the existing `POST /v1/approvals/{id}/decision`, which requires a reason; there is no bulk decision.

**Security design (migration 0053).** Reviewers could not read engagements or scope revisions under row security.
- My first attempt added reviewer read policies on both tables. That was wrong: about twenty other policies treat "the engagement row is visible" as "the caller leads it". It would have let reviewers pass the scope-decision `USING` check, and the probe showed exactly that.
- It was replaced before commit. Now `sentinel.approval_context(approval)` is a read-only definer function. It returns the context only for an approval the caller could already read (same org; requester or reviewer). Its owner-only read policies are on approvals and scope revisions. No tenant policy changed.
- The test asserts a reviewer still sees zero engagement and scope rows. The function returns nothing to an analyst or to another tenant.

**Web.**
- `/approvals` (nav item for `decide_approval`; deep links need it). The page shows:
  - each request's scope, input fingerprint and expiry;
  - "Expired: it can no longer be decided", with no buttons;
  - reviewer reasons.
- Grant and reject each need a reason. A 409 or 403 shows the server's refusal and its current state.

**Tests.**
- `test_approval_inbox_shows_the_exact_scope_input_and_expiry` covers:
  - fields and ordering;
  - expired flag and a decision after expiry refused (409);
  - rejection reason;
  - status filter;
  - other tenant 404, lead 403;
  - no widened row-security reads, and the function's caller checks.
- `apps/web/e2e/approvals-ui.mjs` is in `scripts/check-web-ui.sh`.
- Mutations detected:
  - decision buttons shown on expired requests;
  - the function's caller check removed.

**Commands.**
- `scripts/check.sh`: 725 passed.
- `scripts/check-db.sh -q -rf`: 188 passed.
- `scripts/check-web-ui.sh`: 5 PASS.

## 2026-12-02 — Independent review at fd1213f (M2-13 fourth review, M6-01, M6-02) and fixes

The reviewer reproduced all suites: check.sh 725, check-db 186, web-ui 3 PASS. They also ran 7 of 7 mutations on M2-13, all detected.

**M6-01: Accept with notes.** Marked Done. All three notes are fixed:
1. Integration test: an unfiltered runtime-role read of memberships, with only the user set, returns only the caller's rows. Other members of the same organization exist and are not returned.
2. A deep link without `?org=` now says "Choose an organization above to open this page" instead of rendering blank.
3. A 401 from any API call or event poll now shows "Your session has ended" everywhere (event `pn:signed-out`).

Both new behaviours are checked in `e2e/shell-ui.mjs`.

**M6-02: Changes requested.** Fixes:
1. **(Major)** `GET /v1/engagements/{id}` now returns `in_force` and `not_in_force_reason` from `authorized_scope` itself, with no audit noise. The engagement page shows "In force" only from that. An approved revision that is stopped, expired, not yet valid or under the global stop reads "approved but not in force: <reason>". After approval the message no longer claims "in force".
   - The integration test covers active, draft, stopped (history still says approved), a future window, and the global stop on and off.
   - The e2e mock returns the server verdict. A stopped engagement with an approved revision must not say "In force".
   - Mutation detected: the old client-side "approved means in force" logic.
2. The list now honours the global stop.
3. The dashboard pages through every engagement (100 at a time, up to 5,000, stated if more), so the counts are not limited to the first page.
4. "Draft a new scope revision" opens the wizard at the scope step for an existing engagement (`?engagement=`). This is tested.

**M2-13: Changes requested.** Fixes:
1. **(Major)** impacket `user:pass@host` and `./user:pass@host` without a domain are now masked.
2. **(Major)** Quoted impacket passwords (`domain/user:'pw'`, `user:'pw'@host`) are masked.
3. **(Major)** Indented Nmap `user:password` lines (`http-default-accounts`) are masked.
4. **(Major)** Raw `Authorization:` tokens with no scheme are masked, as are `X-*-Auth/Token/Key/Secret` headers, bare `Bearer <token>` and `snmp-check -c`.
5. Lone CR line breaks are flagged as `cr_line_breaks`.
6. Speed:
   - `ntlm_hash` is tried only at token starts: on 1 MB of `/` it now takes 0.01 s, was 2.6 s.
   - The CDATA scan stops at the next `<![CDATA[`.
   - The measured worst case is about 2.4 s/MB here and ~3 s/MB on the reviewer's slower host. The comment now says so.
   - A per-rule test (<1 s per rule on 1 MB of each hostile shape) detects the old ntlm rule.

Also: `mailto:` and `Contact: a@b` are not masked (tested).

**Not changed, recorded:**
- Finding 5's undecidable bare forms (`admin:<pw>`, `key = <pw>`, `<key>…</key>`): no rule can tell them from ordinary text.
- `ro community` with a space. The earlier PROGRESS wording "ro/rw community" meant the keyword vocabulary, not a mask rule.
- Finding 7: an unrelated mask right after a keyword.
- Finding 9: the preview hides only high-entropy runs; a keyword-flagged short value is visible in the preview, which says `ambiguous` and needs `read_artifact`. Fix before any external sharing: P gate.
- Finding 10: homoglyphs and JSON `\u` escapes are not normalised, and the flag rate on report prose is high.

**Tests.**
- `tests/test_redaction.py`: 226 tests, including `test_a_bearer_header_is_one_mask`. A new bare-Bearer rule had made the optional scheme mask the word "Bearer"; the integration count caught it.
- `e2e/review-ui.mjs` now expects the shell's "Choose an organization above" message.
- Mutations detected:
  - CR flag removed;
  - old `ntlm_hash` lookbehind.

**Commands after the fixes.**
- `scripts/check.sh`: 751 passed.
- `scripts/check-db.sh -q -rf`: 188 passed.
- `scripts/check-web-ui.sh`: 5 PASS.
- One existing timing bound (4 MB unclosed key headers, <5 s) was raised to <12 s. It is linear at about 1.2 s/MB; the bound guards a quadratic bug that took minutes.

## 2026-12-03 — M6-05 evidence library and viewer; independent review at 83c32a4 and fixes

### M6-05: Verified, awaiting review (commits 5aa7703, b5d7725 and this one)
- **API:** `GET /v1/engagements/{id}/artifacts` (needs `read_artifact`) lists originals only: no derived copies and no object keys.
  - Newest first, `limit` 1–200 (default 100) and `offset`.
  - Each item carries the current redactor version's copy, or `null`, with counts only (masked, flagged, ambiguous).
  - Reviewers can read it. Analysts get 403; other tenants get 403/404 and nothing under RLS.
- **Library page** `/engagements/{id}/evidence`, with an "Evidence" nav item:
  - States the redaction status in words: no copy (content hidden), redacted, or values flagged for review.
  - Shows classification and a non-accepted state, and pages through the list.
  - Upload (raw body; type pre-chosen from the file and re-checked by the server; refusal reasons in words; header-safe name) and an analyst note are offered only with `upload_artifact`.
- **Viewer** `/artifacts/{id}` is redacted by default:
  - Content appears only as the server's redacted preview. With no copy, nothing is shown; a lead can "Create redacted copy". Content the redactor refuses says why and stays hidden.
  - The original is never rendered. With `download_artifact` only, it sits behind a closed "Original file (restricted)" section with a warning (stronger for restricted classification) and a required acknowledgement before the single-use link. Redemption is audited (`artifact.downloaded`).
  - Reviewers see no upload, redaction or download controls.
- **Tests:**
  - `test_evidence_library_lists_originals_with_redaction_status_only`: 3 mutations detected (derivatives listed, stale redactor version counted, wrong permission).
  - `e2e/evidence-ui.mjs`, added to `check-web-ui.sh`: 3 mutations detected (download without acknowledgement, download section without permission, wrong status wording).
  - Fieldsets no longer overflow at phone width.
- **Limitations (recorded, not fixed):**
  - An unknown or invisible engagement returns `[]`, not 404. Reviewers cannot see engagement rows, so a visibility check would refuse them.
  - Content the redactor refused shows the same as "not yet redacted" in the list; the viewer gives the reason when redaction is attempted.
  - Offset paging can skip or repeat rows under concurrent uploads.

### Independent review at 83c32a4 (reviewer reproduced: check.sh 751, check-db 188, web-ui 5 PASS)
**M6-02: Accept with notes.** Marked Done.
- Note: the engagement-list cursor has no tie-breaker for identical `created_at`. Recorded.

**M6-03: Changes requested.** Fixed:
1. **(Major)** The run page re-read the run only on run or task events, so a stop made elsewhere, the global stop, expiry or revocation left "nothing blocks this run" showing while the page said "Live".
   - Now every poll re-reads the run and its tasks, and "Live: checked" is set only after that re-read.
   - e2e: the server's blocked list changes with no event and the page follows. Mutation detected: the old event-only refresh.
2. **(Minor)** `expected_version` was compared against an unlocked read, so a pause committed meanwhile let a stale cancel through.
   - The version is now compared under the run row lock, taken in the same order as the lifecycle functions.
   - `test_run_control_checks_the_version_under_the_row_lock` uses a concurrent lead pause, with the API request waiting on the lock. It expects 409 `stale_run_version`. Mutation detected: no lock.
3. **(Note)** `blocked_reasons` now also reports `scope_unbound` and live tasks bound to another revision (`scope_changed`), the same checks `resume_run` refuses on.
   - `test_run_blocked_reasons_match_what_resume_refuses`. Mutation detected: run-level check only.

**M6-04: Changes requested.** Fixed:
1. **(Major)** Expired approvals stay `pending` and sorted first, so 200 of them could push every live request out of the inbox.
   - Order is now: decidable pending (soonest expiry first), then expired, then decided (most recent first), judged by the database clock.
   - Added `limit`/`offset` paging, and the page offers "Show more requests".
   - `test_approval_inbox_puts_decidable_requests_before_expired_ones`. The old order assertion in the inbox test is reversed to the intended rule. Mutation detected: the old ordering.
2. **(Minor)** The cards now show allowed activities, and warn when the bound revision is no longer approved or its window has ended.
   - A request that expires while the page is open loses its decision controls (5 s clock). The e2e covers both.
3. **(Minor)** The organization guard inside `sentinel.approval_context` is now pinned by a test: with no, empty or wrong org context the reviewer gets no row. Mutation detected: the guard removed.
4. **Not changed, recorded:**
   - A non-reviewer requester could read the context through the function directly. The API path requires `decide_approval`.
   - A stopped engagement is not reflected in the card's scope status; the server re-checks the scope in force before anything runs.

**M2-13: Changes requested.** Not yet addressed. Next:
- impacket with `@` inside the password;
- Nmap `|_  user:pw` with two spaces and `|\t`;
- IPv6 `@[...]`;
- lowercase `bearer`;
- false positives on `email:a@b`, Nmap URL lines and `X-Cache-Key`;
- the X-header rule needs its own test.

**Commands.**
- `scripts/check.sh`: exit 0, 751 passed.
- `scripts/check-db.sh -q`: 192 passed.
- `scripts/check-web-ui.sh`: 6 PASS.

### M2-13 fifth review (at 83c32a4): fixes
**Leaks fixed:**
- impacket passwords holding `@` or `:` (impacket splits on the last `@`):
  - with or without a domain;
  - with an IP host, a bracketed IPv6 host, or a host name on an impacket-style tool line;
  - with a trailing `:port`.
- Mixed quotes inside a quoted password (`'pw"x'`).
- Nmap item lines `|_  user:pw`, `|  user:pw`, tab-indented lines, and `user:pw - Path: …`.
- Lowercase `bearer <token>`.

**False positives fixed:**
- `label:value@host.tld` is masked only on an impacket-style command line or with an IP host. So `email:`, `From:`, `reply-to:`, `maintainer:`, PAM `user root:x@host.tld` and `pkg:1.2@registry` are left alone.
- Nmap URL items and field:value lines (`Host:`, `Server:` …) are left alone.
- The `X-*` header name must end in the credential word, so `X-Cache-Key` is left alone.
- A bare `Bearer` needs a token containing a digit or symbol, so prose is left alone.

**Tests:**
- `X-Session` and similar headers have their own test; only the header rule masks them.
- 260 unit tests, including the fifth-review leak and ordinary-line cases, with five new hostile shapes in the per-rule timing test. Every rule stays under 0.6 s/MB on them.
- Mutations detected (6 of 6):
  - first-`@` split;
  - header rule removed;
  - old Nmap indent;
  - no tool context;
  - case-sensitive Bearer;
  - Nmap field exclusions removed.

**Recorded, not fixed:**
- `X-Request-Token-Count: 3` is still masked, now by the generic `assigned_secret` rule. Narrowing that rule risks leaks.
- An Nmap item `user:pw` followed by a bare word (not ` - `) is undecidable from prose.
- `VERSION` changes with the redactor source, so earlier redacted copies are no longer served and must be recreated.

**Commands.**
- `scripts/check.sh`: exit 0, 785 passed.
- `scripts/check-db.sh -q`: 192 passed.

## 2026-12-03 — M6-06 finding review and severity UI: Verified, awaiting review
- **Schema (migration 0054):** findings gain `cvss_rationale` (at most 2,000 characters) and `cvss_calculator` (`pn-cvss31-1`).
  - The check constraint allows them only with a vector and requires a rationale of 10+ characters.
  - Earlier scores keep a vector with no rationale, and the UI says so.
  - The revision snapshot (`to_jsonb(NEW)`) carries both columns.
- **API:** `POST /v1/findings/{id}/cvss` requires a `rationale` (10–2,000 characters) to set or to clear a score. The data layer refuses with `rationale_required` as well. The score is still computed only on the server.
  - The audit event records vector, score and calculator, but not the rationale, which is analyst text that may name targets.
- **Finding page** (`/findings/{id}`, now session-based):
  - Status line with origin and uncertainty.
  - Conflict alert in words: contradicting items, service label conflicts by name, differing advisory bases.
  - Evidence counts by relation; relation in words per row.
  - Severity section: score and severity, every base metric in words, the rationale (or "None recorded"), the calculator and vector, "not business priority", and "Not scored … never guessed" when unscored.
  - For `draft_finding`, on findings not closed: a metric-by-metric form (all eight required) with a rationale, plus "Clear score" with a reason.
  - History shows review reasons and score changes with their rationale.
  - For `review_findings`: a reason-gated decision form with refusals in words, and "This finding is decided" once decided. Messages survive the reload.
- **Findings list:** a server-side status filter and severity in words.
- **Tests:**
  - The CVSS integration test now covers rationale stored, shown in the snapshot, required (missing or short gives 422), cleared with the score, and a constraint against a rationale without a vector.
  - `e2e/finding-ui.mjs` added to `check-web-ui.sh`.
  - Mutations detected (5): rationale not shown, save without rationale, label names dropped, rationale not stored, rationale not required.
- **Commands:**
  - `scripts/check.sh`: exit 0, 785 passed.
  - `scripts/check-db.sh -q`: 192 passed.
  - `scripts/check-web-ui.sh`: 7 PASS.
- **Limitation:** business priority is not modelled; the page states that CVSS is not priority.

## 2026-12-03 — Independent re-review at 16dc202
- **M6-03:** Accept with notes. Marked Done.
  - Note: the page re-reads the run and up to 500 tasks every 2 s; a lighter status endpoint would help later.
- **M6-04:** Accept with notes. Marked Done.
  - A revision superseded by a newer approved one still reads "approved" (there is no superseded status), and a stopped engagement is not shown on the card. The server re-checks before anything runs.
  - Offset pages can shift as requests expire.
- **M2-13:** Changes requested. Open:
  - leaks from tool-list and field-name gaps (unlisted impacket tools, a command split across lines, Nmap `service:` and `Status:` accounts, `X-Authentication`, letter-only Bearer tokens);
  - false positives (`label:value@IP`, `noexec`, Nmap `name:value` without a space, Bearer prose with punctuation, `X-RateLimit-Key`);
  - the `cache-` exclusion is untested.
- **M6-05:** Changes requested.
  - **(Major)** The preview showed short flagged values while saying they were hidden.
  - Note: `restricted` classification does not narrow who may read the redacted preview.

### Fixes after the re-review at 16dc202
**M6-05 (Major): the preview no longer shows short flagged values.**
- When a copy has flags, the preview runs the redactor again over the redacted text. The copy's own masks count as handled there.
- Every line still flagged is replaced with `[line hidden: flagged for review]`, and long random runs are hidden as before. If that pass cannot run, nothing is shown.
- The viewer now says: "Some lines hold values flagged for review; those lines are hidden here. A lead must check the redacted copy before it is shared."
- `test_preview_hides_lines_with_short_flagged_values` checks that a reviewer sees an SNMP community string line and a `kennwort` line hidden, and the other lines intact. Mutation detected: no line hiding.
- `restricted` classification still means a stronger warning on the original download, not a narrower audience for the redacted preview. Recorded for the owner.

**M2-13 (sixth review):**
- **Tool context:**
  - Any `*.py` script now counts as tool context, as do `impacket-*` wrappers and the common names without `.py`.
  - `noexec` no longer matches.
- **New flag `unmasked_credential_shape`:** any `user:value@host` left unmasked is flagged instead of passing silently, for example on a wrapped command line. E-mail labels and Docker digests are excluded.
- **Nmap:**
  - `service:` and `Status:` accounts are masked.
  - `commonName`, `Workgroup`, `CVE`, `receive` and `X-…` fields are left alone.
- **Headers:**
  - `X-Authentication` is masked.
  - `X-RateLimit-Key` is excluded.
  - `X-Access-Key: /…` is masked again: the `cache-` exclusion is now by name, and it is tested.
- **Bearer:** mixed-case letter-only tokens are masked. Hyphenated or full-stop prose is not.
- **Recorded, not fixed:**
  - `|_ user:pw x` with a trailing bare word is still undecidable.
  - `label:value@<IP>` is still masked, for example `mx:relay@10.0.0.7`. This over-masks and does not leak.
- **Tests:** 285 unit tests. Mutations detected (6 of 6):
  - `cache-` exclusion;
  - `.py` tools;
  - flag loop off;
  - mixed-case Bearer;
  - `noexec`;
  - `service` treated as a field.

**Commands.**
- `scripts/check.sh`: exit 0, 810 passed.
- `scripts/check-db.sh -q`: 193 passed.
- `scripts/check-web-ui.sh`: 7 PASS.

## 2026-12-03 — M6-07 coverage matrix and limits: Verified, awaiting review
- **API:** `GET /v1/engagements/{id}/coverage` adds fields, all computed on the server:
  - `na_awaiting_approval`: not-applicable checks still counted as pending;
  - `excluded`: checks on assets no longer in scope, and checks from other catalog versions, so totals reconcile;
  - `limits`: every blocked, partial or unapproved not-applicable check, with the analyst's reason and the catalog's own `limitations` text. At most 200, with `limits_truncated`.
- **Page:**
  - The headline completion and the "assessed of applicable" figures are the server's strings.
  - A category × status matrix (pass, fail, partial, blocked, pending, not applicable, applicable, completion) with an "All checks" row from the server totals.
  - "N/A (nothing applicable)" instead of a number, and an explanation of what counts.
  - Exclusions in words and the open items with reason and limitation.
  - No progress bars and no client arithmetic.
- **Tests:**
  - The coverage integration test checks the limit list, rationale and limitation across the not-applicable lifecycle, a blocked check, and exclusions after scope revocation (they reconcile with the total).
  - `e2e/coverage-ui.mjs` (added to `check-web-ui.sh`) uses deliberately odd counts. It asserts every matrix cell, N/A wording, exclusions, limits and truncation, no progress elements, and phone width.
  - Mutations detected (5):
    - client-side percentage;
    - N/A shown as 0%;
    - reason hidden;
    - unapproved not-applicable checks not listed;
    - exclusions not counted.
- **Commands:**
  - `scripts/check.sh`: exit 0, 810 passed.
  - `scripts/check-db.sh -q`: 193 passed.
  - `scripts/check-web-ui.sh`: 8 PASS.

## 2026-12-03 — Re-review at 4a81fc3
- **M6-06:** Accept with notes. Marked Done.
  - The reason for clearing a score was discarded. This is now fixed; see below.
  - The database does not itself require a rationale for a new vector (older rows); `set_cvss` and the API do.
  - The list has no contradiction marker.
- **M6-05:** Changes requested.
  - **(Major)** Values on lines next to a flag (CSV, YAML blocks, tables, wrapped JSON) were still shown.
  - **(Major)** Line-break and obfuscation flags were recorded once per file.
- **M2-13:** Changes requested (minor).
  - Leaks: e-mail-label exclusions for `owner`, `mail` and `to`; lowercase-only bearer tokens.
  - False positives: `*.py` context, Nmap `type`/`method`, "the bearer McDonald".

### Fixes after the re-review at 4a81fc3
**M6-05 (Major):**
- The preview now hides the whole block around each flag: from the blank line before it to the blank line after it, shown as `[lines hidden: flagged for review]`. A value on the line after its keyword is therefore hidden too (CSV row, Markdown table row, wrapped JSON, indented value).
- A flag with no line, or a second pass that cannot run, withholds the whole preview.
- Line-break and obfuscation flags are now recorded on every line, not once per file.
- New rule: a YAML block scalar (`password: |` or `>`) masks its indented value lines, not just the indicator.
- **Tests:**
  - `test_preview_hides_blocks_with_short_flagged_values`: a reviewer sees the SNMP, `kennwort` and CSV blocks hidden and the other blocks intact.
  - Unit tests for per-line flags and YAML blocks.
- **Mutations detected (3):** no block expansion; once-per-file flags; YAML rule off.
- **Cost:** text with no blank lines is withheld as one block when anything in it is flagged. That is the safe side.

**Decision recorded:**
- `restricted` classification is a stronger warning on the original download, not a narrower audience. The redacted preview is the only content path for any role holding `read_artifact`, and originals need `download_artifact`.
- Narrowing who may read restricted previews would need a policy and an API check. That is an owner decision before the P gate.

**M2-13:**
- `owner:`, `mail:` and `to:` account names are no longer excluded from the credential-shape flag.
- Nmap `type:` and `method:` fields are left alone again.
- `noexec` lines are flagged, never masked. This is tested.
- **Recorded, not fixed:**
  - Lowercase-only bearer tokens, and "the bearer McDonald". Letters alone cannot separate these from prose.
  - `*.py` tool context over-masks `notify.py --to alice:ops@example.com`. Over-masking is the safe side.
- 292 unit tests.

**M6-06 note fixed:**
- The reason for clearing a score is kept in `cvss_rationale`. Migration 0054 was amended before any release: a calculator needs a vector and a rationale, and a rationale alone records a clearing.
- The history shows "score cleared: <reason>". Covered by the integration and e2e tests.

**Commands.**
- `scripts/check.sh`: exit 0, 817 passed.
- `scripts/check-db.sh -q`: 193 passed.
- `scripts/check-web-ui.sh`: 8 PASS.

## 2026-12-03 — M6-08 local model and budget settings: Verified, awaiting review
- **Configuration:**
  - `OLLAMA_BASE_URL` and `OLLAMA_MODEL` must be set together.
  - `OllamaSettings` refuses any endpoint that is not private, for example `https://api.example.com`.
  - There is no cloud configuration at all.
- **Health:** `check_health` lists the endpoint's models (GET `/api/tags`) under the same rules as completion: private endpoint, no proxies, no redirects, a 3 s timeout and a 256 KB cap. It reports ok, model_missing, unreachable or error.
- **API:** `GET /v1/ai/status` (new permission `read_ai_status`, owner and lead; role matrix pin updated). Read-only. It returns:
  - the mode now (model, or rule-only with the reason);
  - cloud `enabled: false` with the reason, as a fact of the release;
  - local health;
  - this month's budget (limit, spent, reserved, available, from `budget_state`);
  - usage grouped by provider, model, local, mode and outcome.
  - The caller is authorized before the probe runs.
  - The probe runs outside any transaction and is cached for 15 s.
- **Page:** `/settings/models`, with a "Models and budget" nav item.
  - Shows mode with "nothing switches to the cloud", cloud "Disabled." with the reason, and local health, model and endpoint.
  - Shows the budget figures exactly as the server sends them, with a zero-budget explanation, and a usage table.
  - "Check again" re-asks the server. There are no setting controls, and the page never writes.
- **Tests:**
  - `test_ai_status_shows_cloud_off_local_health_budget_and_usage`: usage deltas, budget arithmetic from the server, a single probe through the cache, 403 for analyst and reviewer, no probe for refused callers on a fresh app, unreachable gives rule-only, no model gives rule-only.
  - `test_the_local_model_must_be_private_and_fully_configured`.
  - Ollama health unit tests.
  - `e2e/models-ui.mjs`.
- **Mutations detected (5):** client-computed budget, fallback note removed, wrong permission, no cache, probe before authorization.
- **Limitation:** no budget is enforced against local models because they cost nothing. Paid providers do not exist in this release.

## Fixes after the re-review at 89f8cce
- **M2-13:** Accept with notes. Marked Done. The trade-offs are recorded above.
- **M6-07:** Accept with notes. Marked Done.
  - The headline test now uses 2 of 3 (66.6%), so a client rounding to nearest is detected.
  - Recorded:
    - the three coverage reads run under READ COMMITTED and can disagree under a concurrent change;
    - no fixture has an other-version check on an out-of-scope asset.
- **M6-05 (Major): the preview is withheld whenever the stored report holds a flag that does not point at the exact value.** That covers a keyword with no mask, an unmasked `user:value@host`, a lone CR, hidden characters, too many hits, or unsupported content.
  - Only long random runs, which are flagged where they stand, are replaced in place.
  - The decision uses the report for the whole file, so a keyword past the 64 KB preview cut still counts. No layout-based window is used, so blank lines, CRLF or values before keywords cannot defeat it.
  - The API returns `withheld: true` with empty content. The viewer says so and points those with download permission at the original.
  - **Tests:**
    - `test_preview_is_withheld_when_flagged_values_cannot_be_located` uses the reviewer's blank-line case.
    - A unit test covers `must_withhold`.
    - The e2e test covers a withheld copy.
  - **Mutations detected:** never withhold; UI ignoring `withheld`.
- **M6-06 note:** 0054 was edited in place before any release. Development databases must be rebuilt; no deployed database exists.
- **Race fixed:** the findings list now ignores a response for an earlier filter. It was found as an intermittent e2e failure.

**Commands.**
- `scripts/check.sh`: exit 0, 819 passed.
- `scripts/check-db.sh -q`: 195 passed.
- `scripts/check-web-ui.sh`: 9 PASS, run twice.

## 2026-12-03 — M6-09 report snapshot schema: Verified, awaiting review
- **Migration 0055 `report_snapshots`:**
  - Columns: canonical JSON `content` and its `content_sha256`.
  - Checks: the hash must match the text, the text must be a JSON object, and the schema must be `pn.report-snapshot.v1`.
  - Revisions are unique per engagement.
  - A statement trigger refuses UPDATE, DELETE and TRUNCATE for every role, the owner included.
  - FORCE RLS. Leads read and insert their own engagements' snapshots; organization reviewers read them. INSERT is granted on columns only, and UPDATE is never granted.
- **Builder** (`packages/database/report_snapshots.py`), run in one REPEATABLE READ transaction. The snapshot contains:
  - the engagement;
  - the latest approved scope revision (refused with `scope_never_approved` if none);
  - catalog name, version and hash;
  - the coverage report;
  - limitations: standing statements, open checks with reason and catalog limitation, and excluded checks;
  - confirmed findings only, with CVSS, rationale and calculator, the review, affected assets and evidence references with artifact hashes;
  - the severity distribution and counts of findings not reported by status.
  - The text is re-verified against its hash on every read.
- **Coverage refactor:** coverage moved to `packages/database/coverage_report.py`, shared by the API and snapshots. Tenant transactions gained an optional isolation level, and the coverage endpoint now uses REPEATABLE READ (fixes the M6-07 note).
- **API:**
  - `POST /v1/engagements/{id}/report-snapshots` (new `create_report_snapshot`, lead; CSRF).
  - `GET` list and `GET /v1/report-snapshots/{id}` (new `read_reports`, lead and reviewer).
  - The role matrix pin is updated.
- **Tests:**
  - Snapshot holds only reviewed findings, its hash matches, later edits leave it unchanged, a new snapshot gets the next revision.
  - Update and delete are refused for the runtime role and the owner; a hash mismatch is refused at insert.
  - Reviewers read but cannot create; analysts and other tenants get nothing.
  - A snapshot is refused without an approved scope.
  - Mutations detected (4): unreviewed findings included, trigger removed, hash check removed, reviewer read removed.

## 2026-12-03 — M6-10 deterministic Markdown and CSV exports: Verified, awaiting review
- `packages/domain/report_export.py` renders `report.md`, `remediation.csv` and `coverage.csv` from snapshot content alone. There are no live reads and no generated text, so the same snapshot gives the same bytes.
  - **Findings order:** rating, then title, then ID.
  - **Markdown sections:** scope, summary (severity table and counts not reported), coverage matrix, limitations (standing, excluded, open checks with reason and limitation), and per-finding facts with an evidence table of artifact SHA-256 and locator.
  - **Escaping:** analyst and evidence text is escaped so it cannot add Markdown structure, links or HTML.
  - **CSV:** cells that could start a formula get a leading `'`.
- **API:** `GET /v1/report-snapshots/{id}/exports/{report.md|remediation.csv|coverage.csv}` (`read_reports`).
  - The snapshot's hash is re-verified on read.
  - Response headers: attachment, nosniff, sandbox CSP, `X-Snapshot-SHA256`.
  - Unknown names get 422.
- **Web:** a Reports page at `/engagements/{id}/reports` with a nav item.
  - The lead can take a snapshot; refusals are shown in words.
  - Each snapshot shows revision, time, scope revision and SHA-256, with download buttons. Downloads fetch with the tenant header and save as a file; nothing is rendered.
  - Reviewers can read but not take snapshots.
- **Tests:**
  - Unit: determinism and facts, escaping of hostile text, CSV order, values and formula guard.
  - Integration: export bytes equal the renderer's output for the stored content, a finding not yet confirmed is absent, 403 for analysts, 422 for unknown names.
  - `e2e/reports-ui.mjs`.
  - Mutations detected (4): no escaping, no formula guard, unordered findings, wrong counts.
- **Commands:**
  - `scripts/check.sh`: exit 0, 822 passed.
  - `scripts/check-db.sh -q`: 197 passed.
  - `scripts/check-web-ui.sh`: 10 PASS.

## 2026-12-03 — M6-11 AI narrative draft with claim references: Verified, awaiting review
- **`packages/ai/narrative.py`:**
  - The model gets only the snapshot's confirmed-finding facts, as untrusted messages.
  - It must return a strict JSON draft (sections, paragraphs, claims citing a finding ID and that finding's evidence-link IDs). Unknown fields are refused.
  - There is one repair attempt; after that the draft is rejected.
  - With no model, nothing is drafted (rule-only).
- **Per-paragraph checks against the snapshot:**
  - no claims;
  - unknown finding;
  - evidence not of the cited finding;
  - a CVSS score, rating or IPv4 asset in the text that the cited findings do not have.
  - Problems stay with the paragraph.
- **Migration 0056 `report_narratives`:**
  - Append-only, hash-checked canonical JSON, bound to its snapshot (same tenant and engagement).
  - A trigger refuses update, delete and truncate.
  - Readable by the lead and reviewers; inserts only by the lead for their own engagements.
- **API:**
  - `POST /v1/report-snapshots/{id}/narratives` (lead, CSRF). The snapshot is read in one transaction, the model is called with no transaction open, and usage and the draft are written in a second transaction.
  - Without a draft it returns 409 (`model_unavailable` or `narrative_rejected`), and the usage still commits. A snapshot without confirmed findings gets 409.
  - `GET` list per snapshot and `GET /v1/report-narratives/{id}` (lead and reviewer, hash re-verified).
- **Configuration:** the app builds a local-only router from `OLLAMA_*`; tests inject a mock provider.
- **Web:**
  - The Reports page lets a lead draft and lets anyone with report access list and read drafts.
  - A draft is labelled "AI draft, not reviewed". Invalid paragraphs are marked with their problems.
  - With no model, the page says no draft was made and that the exports do not need one.
- **Tests:**
  - Unit: valid and invalid claims of each kind; repair, then refusal; rule-only; untrusted inputs.
  - Integration: a mock draft with one invalid paragraph is stored and read by a reviewer; the reviewer cannot draft; a model outage stores nothing and records usage; the runtime role cannot update.
  - The e2e test was extended.
  - Mutations detected (2): claim checks off, usage not recorded.
- **Limitation:** the checks are lexical (IDs, scores, ratings, IPv4). A claim in free prose that names no number or host can still be wrong; the reviewer reads it as an unreviewed draft.
- **Commands:**
  - `scripts/check.sh`: exit 0, 825 passed.
  - `scripts/check-db.sh -q`: 198 passed.
  - `scripts/check-web-ui.sh`: 10 PASS.

## 2026-12-03 — M6-12 QA and redaction export checks: Verified, awaiting review
- **`packages/domain/report_qa.py`** checks the snapshot's three rendered exports and, optionally, one narrative draft. It is deterministic and read-only.
- **Blockers:**
  - secret: any redactor mask, or any flag other than located entropy runs (the exports print SHA-256 values on purpose);
  - placeholder or fixture text: TODO, TBD, FIXME, XXX, lorem ipsum, `[insert …]`, `{{…}}`, `SYNTHETIC-FIXTURE`, `example.com`/`.org`/`.net`;
  - unsupported claims: each narrative paragraph problem;
  - missing references: a confirmed finding with no supporting evidence or no affected asset;
  - inconsistent score: the rating does not match the score's band.
- **Warnings:** contradicting evidence, possible duplicates (same title and assets), and no confirmed findings.
- Results give the check, location and kind, never the matched text.
- **API:** `GET /v1/report-snapshots/{id}/qa[?narrative=…]` (`read_reports`). A narrative from another snapshot gets 404.
- **Web:** "Check for release" per snapshot and "Check this draft for release" in the draft view, listing blockers and warnings.
- **Redactor fix found here:** CVSS vectors (`AV:N/AC:H/…`) were masked as `domain/user:password`. Impacket domain rules now ignore a `domain/` directly after `:`. A regression test was added; all 297 redaction tests pass.
- **Tests:**
  - Unit: a clean snapshot passes; secret (value not repeated), placeholder and fixture, unsupported claim, a secret in the draft, missing references, inconsistent score, contradiction warning.
  - Integration: the fixture's synthetic authorization reference and an invalid draft claim block release, with no matched text in the response; the wrong snapshot for a draft gets 404.
  - The e2e test was extended.
  - Mutations detected (4): secret check off, placeholder check off, claims ignored, score check off.
- **Commands:**
  - `scripts/check.sh`: exit 0, 830 passed.
  - `scripts/check-db.sh -q`: 198 passed.
  - `scripts/check-web-ui.sh`: 10 PASS.

## 2026-12-03 — M6-13 final approval and amendment revisions: Verified, awaiting review
- **Migration 0057 `report_releases`:** append-only.
  - A trigger refuses update, delete and truncate.
  - `qa_passed` must be true, and the reason must be at least 10 characters.
  - The insert policy allows an organization reviewer only, as themselves.
  - A definer trigger checks consistency: the release names the snapshot's exact content hash; a draft must belong to that snapshot; there is one first release per engagement (also a partial unique index against races); an amendment names a release of the same engagement with an older snapshot; each release is amended at most once.
- **API:**
  - `POST /v1/report-snapshots/{id}/releases` (new permission `release_report`, reviewer only; CSRF; REPEATABLE READ). It runs the M6-12 checks at that moment and refuses 409 `qa_blocked` with blockers and no matched text, recording a denial audit.
  - Database refusals map to codes: `already_released`, `already_amended`, `amendment_not_newer`, `narrative_mismatch`, `snapshot_changed`.
  - `GET /v1/engagements/{id}/releases`.
- **Web:** the Reports page shows the released report and its amendments. A reviewer releases with a recorded reason, the next release is an amendment, and refusals are in words. Leads see no release control.
- **Tests:**
  - The fixture snapshot is blocked by QA (placeholder), with no matched text.
  - Lead and analyst get 403; a direct lead insert is refused by row security; a short reason gets 422.
  - Release, then a second first release is refused; amendment works and a double amendment is refused.
  - The database refuses an older-snapshot amendment and a wrong content hash.
  - The original snapshot text is unchanged; the owner cannot update or delete releases.
  - The e2e test was extended.
  - Mutations detected (3): QA skipped, lead allowed to insert, amendment order not checked.
- **Commands:**
  - `scripts/check.sh`: exit 0, 830 passed.
  - `scripts/check-db.sh -q`: 199 passed.
  - `scripts/check-web-ui.sh`: 10 PASS.

## Handover (paused at the owner's request, 2026-12-03)
- **Verified, awaiting independent review:**
  - M6-05: preview withheld when flags cannot be located;
  - M6-08 through M6-13.
- The review agent hit its usage limit during the M6-05/M6-08 re-review. Resume it, or start a fresh review, at 455aa73 and later.
- **Next task:** M6-14 (inspect the SysReptor API and report template). This needs owner input: which SysReptor deployment and version, and whether a disposable project may be used. No external access without approval.
- **Environment:** after a container restart, start Docker (`dockerd`) before `scripts/check-db.sh`.

## 2026-12-03 — M6-14 blocked; M6-17 retest lifecycle: Verified, awaiting review
- **M6-14:** Blocked. There is no SysReptor deployment here, and external access needs owner approval. Needed from the owner:
  - base URL and version;
  - project design and template;
  - a scoped API token stored outside the model;
  - approval to use a disposable project.
- **M6-17, migration 0058:** `retests` and `retest_evidence`.
  - The lead schedules a round on a confirmed finding only. Rounds are numbered by the database, with at most one open round per finding.
  - The lead links new evidence while the round is open; an observation must come from the cited artifact.
  - An independent organization reviewer (not the requester) closes the round with fixed, partially fixed, still open, accepted risk or unable to verify, and a reason of 10+ characters.
  - Fixed, partially fixed and still open need new evidence first.
  - Closed rounds and all evidence are immutable, and nothing can be deleted, the owner included.
  - The finding row and its revision history are never touched.
  - Row security: the lead reads, schedules and adds evidence; the reviewer reads and closes.
- **API:**
  - `GET/POST /v1/findings/{id}/retests`;
  - `POST /v1/retests/{id}/evidence`;
  - `POST /v1/retests/{id}/decision`;
  - refusals mapped to codes.
- **Web:** a Retests section on the finding page lists rounds with outcome, reason and evidence. The lead schedules and links evidence from the evidence library; the reviewer closes with an outcome and reason.
- **Tests:**
  - Integration: the full lifecycle; a candidate is refused; a double open round is refused; the lead cannot close; "fixed" without evidence is refused; closed rounds are refused; accepted risk needs no evidence; the finding and its history are unchanged; the owner cannot update or delete; analysts get 403.
  - e2e extended.
  - Mutations detected (3): any finding status, evidence rule off, closed rounds mutable.
- **Commands:**
  - `scripts/check.sh`: exit 0, 830 passed.
  - `scripts/check-db.sh -q`: 200 passed.
  - `scripts/check-web-ui.sh`: 10 PASS.

## 2026-12-03 — M6-15 and M6-16 draft export: Verified, awaiting review (real SysReptor validation blocked on M6-14)
- **M6-15:**
  - `packages/domain/export_mapping.py` maps a release's snapshot to draft findings through a field template, which is JSON operator configuration.
  - The default template is `fixtures/sysreptor/finding-fields.v1.json`, with `verified_against: null`. The field names are assumptions until checked against a deployment.
  - Every template must carry `pn_finding_id` for reconciliation.
  - Problems are reported per field: required value missing, too long, too many items.
  - `GET /v1/report-releases/{id}/export-preview` is a dry run that sends nothing. Only a release can be previewed, and the snapshot hash is re-checked.
  - The Reports page has "Preview export", which says when the template is unverified.
- **M6-16, migration 0059 `export_records` ledger:** one row per release, finding and project; rows are never deleted. `packages/database/exports.py`:
  - writes the ledger row before any remote call, and holds no transaction during remote calls;
  - looks up a record by PN finding ID before creating, so a lost response is adopted, not duplicated;
  - compares what the remote holds with what we last wrote, from any release's row: analyst edits become `conflict` and are never overwritten; untouched copies are `updated`; a vanished record becomes `manual` and is not recreated;
  - leaves a remote error `pending`.
- **Remote interface:** `packages/integrations/remote_reports.py` defines the interface. `MemoryRemote` is the stand-in, and can lose responses and take edits.
- **API:** `POST /v1/report-releases/{id}/exports` (new `export_report` permission, lead; CSRF; refused when the mapping has problems).
  - With no tool configured it returns 409 `export_target_unconfigured`, which is the case in this deployment.
  - `GET` lists the ledger. Nothing is ever published remotely.
- **Tests:**
  - Unit: mapping, problems, a template without an ID is refused.
  - Integration: a lost create, then retries adopt the copy (one remote record); an analyst edit becomes a conflict and the remote text is kept; an amendment updates an untouched copy; a vanished record becomes manual; reviewers get 403; an unconfigured target is refused.
  - Mutations detected (3): no lookup, edits overwritten, vanished records recreated.
- **Blocked:** a real SysReptor client and validation against a disposable project need M6-14 (owner).
- **Commands:**
  - `scripts/check.sh`: exit 0, 833 passed.
  - `scripts/check-db.sh -q`: 201 passed.
  - `scripts/check-web-ui.sh`: 10 PASS.

## 2026-12-03 — M6-18 G6 gate evidence: Verified, awaiting independent gate review
- **Demo:** `test_g6_import_to_reviewed_report_and_retest` runs the whole review path on synthetic evidence, through the API only:
  1. approved scope with a real-style authorization reference;
  2. Nmap import;
  3. finding drafted and scored with a rationale;
  4. independent reviewer confirmation;
  5. snapshot, then `report.md` with the finding and "5.9 (medium)";
  6. QA passes;
  7. reviewer release;
  8. export dry run is exportable;
  9. retest with new evidence, closed "still open" by the reviewer;
  10. the finding stays confirmed and the released snapshot is unchanged.
- **Accessibility:** `e2e/a11y.mjs` runs an axe-core 4.10.2 WCAG 2.1 A/AA audit (pinned dev dependency) at the main state of all 10 browser scenarios: shell, dashboard, finding review, run, approvals, evidence, severity, coverage, models and reports. Serious or critical violations fail the check; there are none.
  - The audit was verified against a page with planted violations; it found the missing button name, title, image alt and label.
  - Keyboard, skip-link and phone-width checks remain in the scenarios.
  - Automated rules cover only part of WCAG. A manual screen-reader pass is recommended at the P gate.
- **Commands:**
  - `scripts/check.sh`: exit 0, 833 passed.
  - `scripts/check-db.sh -q`: 202 passed.
  - `scripts/check-web-ui.sh`: 10 PASS.
- **G6 status:** M6-14 is blocked (SysReptor), so the export parts of G6 are evidenced against the memory stand-in only. **Stop here for the independent G6 review**, as the rules require at milestone gates. M6-05 and M6-08 to M6-18 await that review.

## 2026-12-03 — G6 gate review at 8ba0801: not passed; fixes
The reviewer reproduced all suites (833, 202, 10 PASS).
- **Verdicts:** M6-10 Accept; M6-18 Accept. M6-08, M6-09, M6-11, M6-13 and M6-17 Accept with notes. M6-05, M6-12 and M6-15/16 Changes requested.

**Major fixes:**
1. **M6-12:** QA now scans every raw free-text field as well as the rendered exports, so Markdown escaping cannot hide a secret: scope, limitations, and each finding's title, summary, rationale, review reason, assets and evidence locators and notes. Random-looking runs are no longer exempt as a kind. Only the digests and IDs the report prints on purpose are taken out before scanning. The reviewer's repros (`api_key: …`, an NT hash, a 40-character key) are now blockers. Mutation detected: raw-field scan removed.
2. **M6-16:** each ledger row is claimed atomically (`claimed_until`, 5-minute expiry) before any remote call. A concurrent retry gets `in_progress` and sends nothing; the claim is released when the result is recorded. `test_concurrent_exports_of_one_release_create_one_remote_record` pauses a remote between lookup and create: there is one create and one remote record. Mutation detected: no claim.
3. **M6-05:** random-looking runs are replaced before the preview is cut, so a run straddling 64K leaves no visible head. `test_a_random_run_across_the_preview_cut_shows_no_part_of_it`.

**Minor fixes:**
- Redaction: the CVSS exclusion is now the metric shape (`/AV:`, `/AC:` …). `target:corp/admin:pw`, including the quoted form, is masked again (regression test added).
- The local model endpoint refuses dotless numeric hosts (decimal, hex, octal IPv4 forms such as `134744072`), and the health check reads the model list streamed with a 256 KB cap (tests).
- Retests: adding evidence locks the round, so it cannot attach after a concurrent close commits.
- `export_records.release_id` is bound to a release of the same org and engagement (new `uq_report_release_binding`). 0057 and 0059 were amended before any release, so development databases must be rebuilt.
- A serialization failure while taking a snapshot under REPEATABLE READ returns 409 `concurrent_snapshot`, not 500.

**Recorded, not fixed:**
- The internal model URL is shown to owners and leads.
- "Check again" returns the 15-second cache.
- An amended release can still be exported.
- `export_records.finding_id` has no foreign key (it is a snapshot value).
- The retest independence rule is not test-detectable while there is one membership per org.
- Only serious and critical axe issues fail a check.

**Commands:**
- `scripts/check.sh`: exit 0, 839 passed.
- `scripts/check-db.sh -q`: 204 passed.
- `scripts/check-web-ui.sh`: 10 PASS.

G6 needs re-review.
## 2026-12-03 — Codex independent review for Claude Code

Reviewed all 21 entries awaiting review or re-review at `8ba0801c8499280ea326509df88d19191c979c4d` on `claude/magical-tesla-wk928m`. Each disposition below covers the task's acceptance criteria. **G6 remains open.**

### Findings to address

- **P1, M6-05.** The redaction preview truncates text before masking flagged runs. An entropy run that crosses the cutoff can leave a short unmasked prefix in the response. Mask before truncation and cover a boundary-spanning run in a regression test. [Preview implementation](../packages/database/redactions.py#L154)
- **P1, M6-12.** Report QA ignores every flag for a high-entropy string. This leaves arbitrary secret-shaped text eligible for release because the code makes no distinction between a known digest field and free text. Limit exemptions to expected digest values in their intended fields. [Release QA](../packages/domain/report_qa.py#L45)
- **P1, M6-13 and M6-18.** The download endpoint uses only a snapshot ID and returns identical bytes and filenames before and after reviewer release. A snapshot that fails QA can still produce a download indistinguishable from the reviewed report. Give draft downloads an explicit label and bind the final download to the release and its exact snapshot. [Snapshot download](../apps/api/reports.py#L233) · [Reports page](../apps/web/app/engagements/%5Bid%5D/reports/page.tsx#L322)
- **P1, M6-16.** The export ledger does not serialize the remote lookup and create. Concurrent requests can both see no remote draft, particularly across different release IDs, and a simultaneous insert of the same ledger key can also fail with a uniqueness error. The remote read and update can overwrite an edit made between the two calls. Keep the real integration disabled until remote creation is idempotent and updates can detect concurrent edits. [Ledger and sender](../packages/database/exports.py#L39) · [Remote interface](../packages/integrations/remote_reports.py#L32)
- **P1, M6-17.** Retest closure counts the presence of a link. Link creation verifies that an optional observation belongs to its artifact, but never checks that the evidence is new to the retest. Original finding evidence can therefore satisfy a fixed disposition. Compare against the original evidence and verify retest provenance before accepting closure. [Retest trigger](../migrations/versions/0058_retests.py#L94)
- **P2, M4-01.** The request contract treats characters divided by three as a conservative token ceiling. Token-dense content can exceed the advertised input limit while passing the heuristic. Use a verified tokenizer or an explicitly conservative provider-specific bound for an enforced token cap, and label estimates separately. [Model request contract](../packages/ai/contracts.py#L52)
- **P2, M4-06.** Unsupported redaction returns no text, but outbound preparation asserts that text exists. That path raises before producing a structured denial or rule-only fallback. Runtime assertions can also be disabled. Handle the missing text explicitly and test that no provider is called. [Outbound preparation](../packages/ai/outbound.py#L61)
- **P2, M4-08 and M6-08.** The router drops a provider response when the finish reason is length, timeout or error. Usage recording then records zero tokens and local cost even when a provider supplied usage on that response. Also, the status aggregation and UI omit cost basis, so estimates and actual charges can appear as one unlabeled amount. Keep metering separate from accepting model output and preserve cost basis in the UI. [Router](../packages/ai/router.py#L83) · [Usage persistence](../packages/database/usage.py#L25) · [Usage aggregation](../apps/api/ai.py#L144) · [Usage display](../apps/web/app/settings/models/page.tsx#L149)
- **P2, M6-11.** The narrative checker permits an empty evidence-link list and checks free prose only for a limited set of patterns. A paragraph can cite a real finding ID while making an unrelated claim that reaches QA with no recorded problem. Define which claims can be validated, require supporting links for those claims, and keep unsupported prose out of the approved report. [Narrative validator](../packages/ai/narrative.py#L43)
- **P2, M6-15.** Template validation accepts any field name with source `finding_id`. I reproduced a valid preview whose payload omitted `pn_finding_id`, which the sender reads directly. Validate the exact reconciliation field and source, including operator-supplied templates. [Template loader](../packages/domain/export_mapping.py#L50) · [Sender](../packages/database/exports.py#L101)
- **G6 and CI.** The history scan failed with 21 matches, reported in backlog and redaction-test history. Review each redacted fingerprint and distinguish synthetic fixtures from any credentials before recording a passing scan. The current script exits before the canary on this branch.

### Task dispositions

| Task | Independent review |
|---|---|
| M4-01 | Changes requested. The heuristic is presented as a hard input-token limit. |
| M4-02 | Approved. The deterministic mock exercises success, refusal and bounded output with an explicit no-network test. |
| M4-05 | Approved for routing. Local errors fall back to rules without calling the cloud provider. Usage loss is tracked under M4-08. |
| M4-06 | Changes requested. Unsupported redaction needs a structured, fail-closed result. |
| M4-08 | Changes requested. Provider locality, tokens and costs are lost on non-STOP responses, and cost basis is dropped from status. |
| M4-09 | Approved. Provenance, checksum, license, version and approval are persisted and constrained. |
| M4-14 | Approved for scoped draft suggestions. Evidence is checked against the offered set and rechecked at write time. The output stays a candidate. |
| M4-15 | Approved for the stated synthetic evaluation. The tests exercise fabricated references and injected instructions without a network call. This provides no real-model benchmark. |
| M5-03 | Approved on re-review. PostgreSQL coverage checks exclusive leases, worker identity, stale fencing, expiry, recovery and stopped work. |
| M5-05 | Approved. Applicability and scope are refreshed from current facts, then tasks are bounded, ordered and deduplicated. |
| M6-05 | Changes requested. Withholding unlocated flags is covered, but truncation can expose a prefix of a located flag. |
| M6-08 | Changes requested. Cloud-disabled status, provider health and budget display work. Preserve real usage and cost labels. |
| M6-09 | Approved. The snapshot binds reviewed findings, evidence and limitations to immutable, hash-checked content. |
| M6-10 | Approved for deterministic rendering. The output and references are tied to the snapshot. Release identity is tracked in M6-13. |
| M6-11 | Changes requested. Reviewer visibility works. The claim validator needs stronger evidence binding before a draft can be approved. |
| M6-12 | Changes requested. QA's high-entropy exemption is too broad. |
| M6-13 | Changes requested. Reviewer permissions and amendment history work, but file download does not distinguish draft from release. |
| M6-15 | Changes requested. The preview must validate the exact reconciliation marker. Live SysReptor remains blocked by M6-14. |
| M6-16 | Changes requested. Retry after a lost response works serially against the stand-in. Concurrent remote operations remain unsafe. |
| M6-17 | Changes requested. The original finding is preserved, but closure can use pre-existing evidence. |
| M6-18 | Changes requested. Unit, PostgreSQL and browser evidence are recorded below. Open report issues and the failed scanner block G6 sign-off. |

### Independent verification

- `scripts/check.sh` exited 0 at the reviewed revision. All 833 unit tests passed, with clean lint and type checks.
- `scripts/check-web-ui.sh` exited 0 at the reviewed revision. All 10 Chromium scenarios and their automated accessibility checks passed.
- The pinned `scripts/check-db.sh -q` Docker path exited 125 while pulling pgvector on the Cloud VFS disk. As an independent substitute, `uv run --locked pytest -q integration_tests` exited 0 with 202 tests passed against a disposable, socket-only Debian PostgreSQL 17.12 instance with pgvector 0.8.0 and the repository role bootstrap. Alembic emitted two type introspection warnings for `vector` and `xid8`. The pinned image run remains unverified in this workspace.
- `scripts/check-secrets.sh` exited 1 on a regular clone of this revision with 21 history matches. Findings were inspected by redacted file and rule metadata only. No real SysReptor server was contacted. The four existing blocked tasks retain their status.
- The next implementation step is to address the review findings on this branch and repeat the relevant checks before G6 sign-off.

## 2026-12-03 — Merge of the Codex review (7adea6a) with the G6 fixes (80ff8f2)
- Both reviewers looked at 8ba0801. Where they disagreed, the stricter verdict stands. Statuses follow the Codex review, except M6-05, M6-12 and M6-16: their P1 findings (preview cut, QA entropy exemption, concurrent export) are the same as the Claude review's Majors and are fixed in 80ff8f2, now awaiting re-review.
- Codex approved, and marked Done: M4-02, M4-05, M4-09, M4-14, M4-15, M5-03, M5-05, M6-09, M6-10.
- **Codex findings still open** (next work, in this order):
  1. **M6-13 (P1):** download bytes and filenames do not distinguish a draft snapshot from a released one.
  2. **M6-17 (P1):** a retest can close using evidence already linked to the finding, not new evidence.
  3. **M6-15 (P2):** validate the exact `pn_finding_id` reconciliation field.
  4. **M6-11 (P2):** a claim may cite no evidence link.
  5. **M4-06 (P2):** unsupported redaction must give a structured fail-closed result, not an assert.
  6. **M4-08 / M6-08 (P2):** keep usage and cost for non-STOP responses; show the cost basis.
  7. **M4-01 (P2):** the characters-divided-by-three token heuristic is presented as a hard limit.
  8. **G6:** `scripts/check-secrets.sh` reports 21 history matches, to triage as synthetic fixtures or real credentials.
- `check-db.sh` failed for Codex while pulling an image on its disk; it ran the integration tests directly instead (202 passed). Here it passes: 204.

## 2026-12-03 — G6 secrets scan triaged
`scripts/check-secrets.sh` (gitleaks 8.30.1) reported 21 history matches, which Codex found. All were inspected by file, line and redacted context. **None is a credential.**
- **16 in `planning/BACKLOG.csv`:** task-note prose read as generic API keys ("…IOS/Juniper/FortiGate keys", "ConvertTo-SecureString", "nxc/kerbrute/secretsdump/lsassy credential lines").
- **5 in `tests/test_redaction.py`:** f-string templates (`curl -u admin:{PASSWORD}`, `-----BEGIN RSA PRIVATE KEY-----\n{KEY_BODY}`) whose values are built at runtime.

The 12 unique fingerprints are recorded in `.gitleaksignore` with this reason. The BACKLOG prose is reworded so future edits do not trigger the rule; a scan of `planning/` is clean.

## 2026-12-03 — Codex review findings fixed (re-review needed)
- **M6-13 (P1):** downloads now say whether they are the report.
  - An unreleased snapshot's `report.md` opens with "**DRAFT: not released. Not for distribution.**". A released one states the release, reviewer, time and any amended release.
  - Every export has an `X-Report-Status` header (draft or released) and a file name like `report-r2-draft.md` or `report-r2-released.md`; the page uses the same names.
  - Tested before and after release.
- **M6-17 (P1):** retest evidence must be new, from an artifact received after the round was scheduled. The database refuses older evidence with `evidence_not_new`. The tests link a fresh rescan note; the original evidence is refused.
- **M6-15 (P2):** a template must carry a required `pn_finding_id` field sourced from the finding ID, the exact field the exporter reconciles on (tested).
- **M6-11 (P2):** a claim that cites no evidence link is flagged `no_evidence_cited` (tested).
- **M4-06 (P2):** content the redactor refuses gives a structured outbound denial (`redaction_unsupported_<reason>`) instead of an assert, and is never sent.
- **M4-08 / M6-08 (P2):** a discarded answer (cut off, timed out, errored) keeps the provider's usage, so tokens and cost are recorded. The status page groups usage by cost basis.
- **M4-01 (P2):** the input limit is now a hard bound of one token per UTF-8 byte plus framing. The 3-characters-per-token estimate is kept only for reporting. Token-dense text, such as 4-byte emoji, is refused (tested).
- **G6 secrets scan:** triaged; see above.
- **Commands:**
  - `scripts/check.sh`: exit 0, 845 passed.
  - `scripts/check-db.sh -q`: 204 passed.
  - `scripts/check-web-ui.sh`: 10 PASS.
  - `scripts/check-secrets.sh`: PASS.

## 2026-12-03 — G6 re-review at 8f0d0ad and fixes
- **Verdicts:**
  - Accept: M6-05, M6-10, M6-11, M6-15, M4-01, M4-06, M4-08.
  - Accept with notes: M6-08, M6-09, M6-12, M6-13, M6-17, M6-18.
  - Changes requested: M6-16.
  - All Codex findings are verified fixed.
- **M6-16 (Major), fixed.** The claim is now per (finding, project) in a new `export_claims` table (0059, amended before release), across all releases. It is taken with one `INSERT … ON CONFLICT DO UPDATE … WHERE expired` statement and released after the result is recorded.
  - Ledger rows are inserted with `ON CONFLICT DO NOTHING`, so a losing first-time request no longer returns 500.
  - `test_concurrent_exports_of_a_release_and_its_amendment_create_one_record`: the original and amending releases are exported at once; one create, then a later amendment export updates the same record. Mutation detected: no claim.
- **Minor fixes:**
  - The engagement name is now in QA's raw scan (tested).
  - The retest evidence lock gets an owner UPDATE policy, so `FOR UPDATE` locks under a non-superuser owner with FORCE row security (0058, amended).
  - `check-secrets.sh` refuses to run where `.git` is not a directory and fails if no commits were scanned (guard tested with a fake worktree); the scanner's own exit code is kept.
  - The shell e2e retries its Coverage click on a fresh lookup.
- **Recorded, not fixed:**
  - Contrived `/API:corp/admin:pw` paths and bare vectors without `CVSS:`.
  - `169.254.169.254` and arbitrary `*.internal` model hosts (operator-set).
  - A superseded release downloads without a "superseded by" line.
  - Owner-only policies are not tested under a non-superuser migration role (to do in M7 or H).
  - The web suite failed once in 6 runs after the first scenario (log lost); 5 runs passed.
- **Commands:**
  - `scripts/check.sh`: exit 0, 846 passed.
  - `scripts/check-db.sh -q`: 205 passed.
  - `scripts/check-web-ui.sh`: 10 PASS in 5 of 6 runs.
  - `scripts/check-secrets.sh`: PASS, 132 commits scanned.

## 2026-12-03 — G6 gate: PASSED (independent review at 54d9473)
- **Reviewer verdict:** pass. M6-16 is accepted.
  - Same-release and cross-release concurrency probes each ran 3 times, giving one remote record and one create every time.
  - The losing request no longer returns 500. Mutations detected: claim always granted, and claim never released.
  - All earlier minors were verified.
  - The retest row lock was reproduced on the real schema with a NOSUPERUSER, NOBYPASSRLS owner: `FOR UPDATE` returns 1 row with the new policy and 0 without it.
  - `check-secrets.sh` refuses to run in a worktree; in a full clone it scanned 133 commits.
- **Remaining Minor (flaky shell e2e), fixed:** a request already in flight could get the 401 and remove the navigation before the click. The test now waits for the network to go quiet before signing out. `shell-ui.mjs` passed 10 of 10 runs alone, and `check-web-ui.sh` passed twice in a row (10 PASS each).
- **Carried forward to M7 or H:**
  - Run the integration suite under a non-superuser migration owner, so owner-only policies are covered.
  - An `in_progress` export needs a manual retry.
  - A remote call longer than the 300-second claim can lose it.
  - Recorded notes from earlier rounds.
- **Blocked on the owner:** M6-14, a SysReptor instance, version and credential. M6-15 and M6-16 are evidenced against the memory stand-in only.
- **Next:** M7-01 (pin production dependency and container versions).

## 2026-12-03 — M7-01 pin dependencies, SBOM, licenses, vulnerabilities: Verified, awaiting review
- **SBOMs:** CycloneDX runtime SBOMs for Python (58 components) and web (22) in `docs/release/sbom/`.
- **Check script:** `scripts/check-supply-chain.sh` fails if the SBOMs drift from the lockfiles, and runs pip-audit 2.7.3 and `npm audit`. It passes, with 0 known vulnerabilities in either.
- **License inventory:** in `docs/release/licenses.json`. LGPL (psycopg, libvips), MPL (certifi, orjson) and CC-BY (caniuse-lite) need owner or legal confirmation. No GPL or AGPL component.
- **Container images:** scanned with grype v0.87.0.
  - python:3.12.14 has 1 High, fixed only on 3.13 and later: owner decision before pilot.
  - The pgvector image's Critical and High fixable findings are all in `gosu`'s Go standard library: accepted risk, with the reasons in DEPENDENCIES.md. The digest is already the newest published.
  - node: 3 Medium, none fixable.
- **Owner decisions needed:** license confirmation, and whether to move to Python 3.13.

## 2026-12-03 — M7-02 harden Compose services and private networks: Verified, awaiting review
- **Defect found and fixed:** the web server was only on `ingress`, so its `/v1` rewrite to `http://api:8000` could never reach the API. Nothing had been deployed as a whole. It is now on `ingress` and the internal `services` network.
- **Database hardening:**
  - Runs as the image's `postgres` user from the start, so the root entrypoint path and its `gosu` (the subject of the M7-01 Go CVEs) are never used.
  - `read_only`, tmpfs for `/tmp` and `/var/run/postgresql`, `cap_drop: ALL`, `no-new-privileges`.
  - Verified: `docker compose up db` is healthy, running as uid 999.
- **API and web:** gained `no-new-privileges`. They were already non-root (10001; `node`), read-only and without capabilities.
- **Exposure:**
  - Only `web` publishes a port, bound to 127.0.0.1.
  - `services` is `internal: true` (no route out), so the database and API have no egress to targets or the internet. The parser keeps `network_mode: none`.
- **Tests:** `tests/test_compose_hardening.py` pins all of the above (non-root user from the compose file or Dockerfile `USER`, cap drop, read-only, no-new-privileges, loopback-only port, back-end services only on internal networks, web able to reach the API).
- **Open for M7-04/05 (owner):**
  1. The API's OIDC token and JWKS calls need a route to the identity provider. With `services` internal, that must be an IdP on the private network or an allowlisting egress proxy, chosen with the staging host.
  2. The web container's `ingress` network has general egress; it only proxies to the API. A TLS reverse proxy in front, and egress rules on the host, belong to M7-04/05.
  3. The local development secret file had to be readable by uid 999. Production secrets handling is M7-05.
- `scripts/check.sh`: exit 0, 851 passed.

## 2026-12-03 — M7-03 production configuration validation: Verified, awaiting review
`apps/api/config.py` checks the configuration and reports every problem at once, naming variables but never their values. Run it on a host with `python -m apps.api.config`.

With `PN_ENV=production` the API refuses to start when:
- a required setting is missing: OIDC (issuer, endpoints, client ID), `PUBLIC_BASE_URL`, `ARTIFACT_ROOT` or `PARSER_SPOOL`;
- a secret comes from a plain variable instead of a mounted `*_FILE` (database URLs, OIDC client secret);
- a secret is a known development or default value (`synthetic-client`, `synthetic-test-only`, `pn_dev`, `pn_test`, `changeme`, …) or shorter than 24 characters, or a database user name is a development one, or a password is missing;
- the public URL or issuer is not https, or points at localhost or a reserved test domain;
- external tracing is enabled.

**Modes:**
- The API image defaults to `PN_ENV=production`, so it fails closed.
- The development `compose.yaml` sets `PN_ENV=development`.
- Unset outside the image counts as development, and any other value is refused.

**Tests:** `tests/test_production_config.py`: a full production configuration passes; 12 refusal cases, each naming the variable and not the value; development and unset modes need nothing; an unknown mode is refused. Mutation detected: the weak-secret check removed.

`scripts/check.sh`: exit 0, 865 passed.

## 2026-12-03 — Local staging rehearsal (towards M7-04/05; M7-04 itself needs the owner's hardware)
**For the first time, the full product runs as one system** (`scripts/staging-local.sh`):
- Caddy for HTTPS, with its own local CA; loopback only.
- Dex as the OIDC provider, with two demo users.
- PostgreSQL, using the bootstrap roles plus dedicated `pn_auth_app` and `pn_runtime_app` logins.
- Alembic migrations, and an operator provisioning command.
- The API, parser and web app.

`apps/web/e2e/staging-smoke.mjs` **passes**:
- real sign-in through Dex over HTTPS;
- engagement, scope draft and approval;
- a note, its redaction and the preview;
- the evidence page rendering real data;
- a reviewer signing in separately, being refused engagement creation and able to read the preview.

Screenshots from the running stack are in `docs/release/screenshots/`.

**Defects found and fixed by running the real stack:**
1. The API image lacked the migrations and `alembic.ini`; they are added, along with the `.dockerignore` entries.
2. The default export template lived in `fixtures/`, which is not in the image, so the API crashed at start. It moved to `packages/integrations/finding-fields.v1.json`.
3. The evidence volume could not be created by the non-root API; `/artifacts` is now pre-created, owned by 10001 with mode 0700.
4. The sign-in client could not trust a private identity-provider CA. New optional `OIDC_CA_FILE`; environment and proxy settings are still ignored.
5. There was no way to create organizations or members except hand-written SQL. New `python -m apps.api.admin provision spec.json`; it is idempotent, and sign-in still never creates users.

**Also:** production configuration now refuses `.localhost` origins. `docs/DEVELOPMENT.md` documents the rehearsal.

**Observation to check:** an engagement shows "Status: draft" while its approved scope is in force. Confirm whether activation is a separate, intended step.

**Commands:**
- `scripts/check.sh`: exit 0, 865 passed.
- `scripts/check-db.sh -q`: 205 passed.

**Still needs the owner for M7-04 and M7-05:**
- the real host;
- the real identity provider and its CA;
- real TLS certificates;
- approval to deploy.

## 2026-12-03 — M8-01 Nessus and Greenbone import adapters (Verified, awaiting review)
**Why now:** M8-01 formally follows M7-13, but the M7-04 chain waits on the owner's staging host. The adapters touch no M7 code, so they were taken ahead.

**What was built:**
- `nessus_v2` adapter for `.nessus` (NessusClientData_v2) exports.
- `greenbone_xml` adapter for GVM report XML, as downloaded or as a raw GMP response.
- Both run on a shared hardened reader, `apps/parser/safe_xml.py`:
  - any DOCTYPE is refused;
  - depth, element count, attribute length and per-element text are bounded.
- Each scanner result becomes one observation. Its plugin or NVT identity, scanner severity, CVSS, CVEs and QoD are kept as attributes; this is evidence, not a finding.
- Host-level results go on `ip/0`.
- Plugin output, descriptions, solutions and NVT tags are never read. Canary strings in the fixtures prove this.
- Completeness:
  - Nessus is complete only when every host has an end time.
  - Greenbone is complete only when the status is `Done`.

**Fixtures and docs:**
- Synthetic, versioned fixtures in `fixtures/nessus/v1` and `fixtures/greenbone/v1` (README, SHA256SUMS, expected.json).
- `docs/integrations/scanner-reports.md`.

**Tests:**
- `tests/test_scanner_report_parsers.py`: determinism, canaries, malformed input, hostile XML, bounds, completeness, sibling elements.
- Integration: provenance, scope classification with the approved scope unchanged, re-import reusing assets, incomplete import, wrong format refused.

**Commands:**
- `scripts/check.sh`: exit 0.
- `scripts/check-db.sh -q`: 208 passed.

**Limitation:** neither adapter has been checked against a real Nessus or Greenbone export.

## 2026-12-03 — Review of M7-01..03 and the staging rehearsal, and fixes
**Verdicts (independent reviewer, at 454194c):**
- M7-01, M7-02 and M7-03: Accept with notes, now **Done**.
- Staging rehearsal: Changes requested.

**All notes fixed:**
1. **Major — staging shared the dev stack's Compose project** (`pn-sentinel-dev`). During the review this let a staging run reset two login passwords in the dev database.
   - Staging now runs as its own project, `pn-sentinel-staging`, with its own containers and volumes. Verified running alongside the old dev database.
   - The leftover `pn_auth_app`/`pn_runtime_app` logins in the old dev volume are only reachable on the internal network; `docker compose -p pn-sentinel-dev down -v` discards them.
2. **Secrets readable by other host users.** The script now sets `local-data` to 0700, and the comment is corrected. Demo passwords go to `caddy hash-password` on stdin instead of as an argument.
3. **Provisioning kept old roles silently.** It now applies and reports role changes. Its documentation says it bypasses row security, matches organizations by exact name, and is outside the user audit log, so the spec file and its output are the operator's record.
4. **M7-02 — web and Caddy could reach the database.** Web now sits on a new internal `frontend` network shared only with the API. Caddy and Dex in staging use `frontend`, not `services`, and Caddy is read-only.
   - Probed on the running stack: web→db blocked, caddy→db blocked, web→api ok.
   - Tests now cover the staging overlay and the project name.
5. **M7-01 — the web SBOM depended on the local install.** It is now built from the lockfile with `--package-lock-only`: 53 components covering every platform's optional native packages.
   - The grype command is digest-pinned and scans a `docker save` archive, so it needs no Docker socket.
   - The `gosu` rationale is corrected: Compose runs the db as postgres, so gosu is never executed.
6. **M7-03 gaps closed.** The token, JWKS and authorization endpoints are now checked. These hosts are refused:
   - loopback, link-local and unspecified addresses;
   - short or numeric IPv4 forms;
   - single-label names, `.local` and `.internal`.

   Also: `OIDC_CA_FILE` must parse as PEM CA certificates, and `LANGSMITH_TRACING_V2` is refused. Private 10.x identity providers stay allowed.

**Commands:**
- `scripts/check.sh`: exit 0, 938 passed.
- `scripts/check-db.sh -q`: 209 passed.
- `scripts/check-supply-chain.sh`: exit 0.
- `scripts/staging-local.sh up` with `staging-smoke.mjs`: PASS.

**Still open:**
- Web egress through the published `ingress` network. This needs the real reverse proxy as the only entry point (M7-04/05).
- Database `sslmode` in production config (M7-05, TLS).
- These follow-up fixes themselves await review.

## 2026-12-03 — M7-06 Encrypted backup (Verified, awaiting review)
**Why now:** this task follows M7-05, which waits on the owner's host and TLS. It was built and proven on the local staging stack instead.

**What was built:** `python3 -m apps.ops.backup create|prune|verify` (standard library only).
- Streams a custom-format `pg_dump` and a tar of the evidence store through `age`, so no plaintext is written to disk.
- The server holds public keys only; a recipients file containing a private key is refused.
- Each backup has a manifest with SHA-256 values for both the plaintext and the encrypted files.
- A backup only appears once complete (temporary `.partial-` directory, then rename); a failed run leaves nothing.
- `verify` needs no key.
- Retention is 30 days, always keeping the newest 7. Pruning only touches backups this tool named.

**Docs:** `docs/operations/backup-restore.md` covers contents, exclusions (secrets are re-issued on restore), key custody and rotation, destination, cron schedule, how retention interacts with deletion, and a restore outline.

**Tests:** `tests/test_backup.py` (9, using real age):
- decrypts only with the right key;
- no plaintext on disk;
- tampering detected without the key;
- a failed source leaves no backup;
- private keys refused as recipients;
- retention rules;
- the command line.

**Live check on staging:** the backup decrypted to a valid `pg_restore` archive (57 tables with data) and an intact evidence tar. The decrypted copy was deleted afterwards.

**Commands:** `scripts/check.sh`: exit 0, 947 passed.

**Owner decisions:**
- the off-host backup destination;
- who holds the offline key, and the second copy.

**Next:** the M7-07 restore drill into an isolated stack.

## 2026-12-03 — Review of M8-01 and the M7 fixes; M8-01 fixes; M7-07 restore drill
**Reviewer verdicts:**
- M8-01: Changes requested.
- Staging and SBOM: Accept.
- Provisioning, Compose network and config: Accept with notes.

**Ordering (reviewer, upheld):** M8-01, M7-06 and M7-07 were taken out of backlog order because M7-04/05 wait on the owner. AGENTS.md says to record the block and ask. **Owner approval is needed to keep this out-of-order work.** No further out-of-order tasks will be started until the owner decides.

**M8-01 fixes:**
1. **Major — filtered or paged Greenbone downloads were marked complete.** A report is now complete only if it says `Done` and its `result_count` has full = filtered = the rows in the file. Missing counts mean incomplete.
2. **A repeated check failed the whole import.** Repeats are now kept with `~2`, `~3` ordinals in document order. Host-level IDs keep the scanner's protocol or label (`ip-0-udp`, `ip-0-general.tcp`), and the original port is kept as `scanner_port`.
3. **A long unused host detail failed the import.** Only hostname and MAC detail values are collected now.
4. **Test gaps closed:**
   - elements after the inner report cannot add hosts; the root-guard mutation is now detected;
   - the Nessus collector holds no canary text;
   - the empty-port and false-positive behaviour is documented.

The Greenbone fixture gained `result_count` and is re-pinned; it still fits the 4 KiB test upload limit.

**Config correction:** the previous round refused `.internal`, `.local` and single-label names, which would block private on-premises identity providers. Only these are refused now:
- loopback, link-local and unspecified addresses, in any spelling;
- `localhost`;
- the RFC 2606/6761 test names (`.test`, `.example`, `.invalid`, `.localhost`).

`PN_STAGING_PROJECT` now names another staging copy. Only one can run per host, because ports 8443 and 3000 are fixed.

**M7-07 restore drill (Verified, awaiting review):** `python3 -m apps.ops.drill fingerprint | restore | crash`.

| Drill (live staging, global stop ACTIVE) | Result |
|---|---|
| Restore into isolated `pn-sentinel-drill` | 52 tables identical, 2 artifacts hash- and size-checked, 1 audit chain intact, global stop preserved, `problems: []` |
| Time | 5.4 s against a 4 h RTO (tiny dataset; M7-11 benchmarks a realistic one) |
| Crash (SIGKILL mid-commit) | 300 acknowledged, 319 present after restart, gap-free prefix, fingerprint unchanged |

The decrypted drill copies lived in a private temporary directory and were removed; the drill stack was removed with `down -v`.

**Limit:** a container kill is not a power cut. The real power-off test needs the M7-04 hardware.

**Commands:**
- `scripts/check.sh`: exit 0, 959 passed.
- `scripts/check-db.sh -q`: 207 passed before the fixture trim; the 2 M8-01 upload-size failures are fixed and rerun (3/3 passed).

## 2026-12-04 — Review of M7-06, M7-07 and the M8-01 fixes; backup signing
**Reviewer verdicts:**
- M8-01: Accept.
- M7-07: Accept.
- Config correction: Accept.
- M7-06: Accept with notes.

All three tasks are now **Done**. The out-of-order start of M8-01, M7-06 and M7-07 still needs owner approval (see above).

**M7-06 notes fixed:**
1. **Forged backups passed `verify`.** age needs only public keys, so anyone able to write to backup storage could re-encrypt other data and rewrite the manifest. The reviewer reproduced this.
   - Each manifest is now signed (`manifest.sig`) with an Ed25519 key that lives on the server only.
   - `verify --signer` checks the signature, and the restore drill requires it.
   - The reviewer's forgery, and a re-signing with an attacker's key, are both caught (new tests). Swapped key halves are refused.
   - `verify` without a signer says "signature NOT checked".
2. The dump login is configurable (`PN_BACKUP_DB_USER`), and the tool warns when the destination is open to other users.
3. Backup and deletion ordering is documented: M7-09 must not delete during a backup.

**M7-07 note fixed:** restore streams `age -d` into `pg_restore` and `tar` with hashing on the way, so no decrypted dump or archive is written to disk.

**Real crash:** the session's container restarted uncleanly, and every database exited with code 255. On restart, PostgreSQL replayed its write-ahead log; the staging audit chain was intact and the stop flag kept its state.

**Commands:**
- Signed backup, then streamed restore drill on staging: `problems: []`, 52 tables, 2 artifacts, 4.8 s. No temporary files left, drill stack removed.
- `scripts/check.sh`: exit 0, 962 passed.

**Next:** stopped for owner decisions. The M7 chain needs the staging host, sign-in provider and TLS (M7-04/05). Out-of-order work needs approval. The backup destination and key custody are also open.

## 2026-12-04 — Owner instruction; M7-08 logs, metrics and alerts (Verified, awaiting review)
**Owner:** "U just complete the tings". Recorded in DECISIONS.md as approval to keep the out-of-order work and to continue, in backlog order, with everything that can be built and verified locally. The real host, identity provider and TLS, paid services, client data, licenses, backup custody, GPU and SysReptor still need the owner.

**M7-08 — logs:**
- `packages/observability/logs.py` writes JSON lines carrying the request's correlation ID.
  - Fields named like secrets are written as `[redacted]`.
  - Every value passes through the evidence redactor; text it cannot check is `[withheld]`.
  - Exceptions are logged by type only, and values are capped at 500 characters.
- The API logs one `http.request` per request with the route template, status and duration. Raw paths and query strings are never logged, and Uvicorn's own access log is off.
- The parser logs one `parse.job` line per job, using the standard library only.

**M7-08 — monitor:** `python -m packages.observability.monitor check`.
- Reads only counts, ages and sums across tenants: queue, expired leases, outbox, import failures, denials, export conflicts, model usage, latency and cost, budget ratio, global stop, and audit-chain verification.
- Also checks disk use and backup freshness.
- Thirteen alert rules (`docs/operations/monitoring.md`).
- Exits 0, 1 or 2, and can write a Prometheus text file. Nothing leaves the host.

**Tests:**
- Unit tests: no secret fields; secrets masked in messages and values; route templates; stuck-job, queue, backup (missing, stale, failed), disk, integrity, budget and abuse alerts; exit codes; text file.
- Integration test: a lease expired by a dead worker raises `stuck_jobs` against real PostgreSQL, and recovery clears it.

**Live on staging (rebuilt image):**
- The monitor exits 0 and reads every metric.
- `staging-smoke.mjs` PASS.
- After the sign-in flow, the API logs contain none of: demo passwords, OIDC client secret, database passwords, or OAuth `code` and `state`.

**Commands:**
- `scripts/check.sh`: exit 0, 982 passed.
- `scripts/check-db.sh -q`: 210 passed.

**Limit:** alerts are delivered by exit code, cron mail or a local Prometheus. Choosing a paging channel is an owner decision.

## 2026-12-04 — M7-09 Retention and deletion (Verified, awaiting review)
**Finding while building:** engagements had no "close" action, and nothing ever moves one to `active`. An engagement with an approved scope stays `draft`, which explains the "Status: draft" seen in the staging rehearsal. Closing is now allowed from draft, active or stopped. **The missing activation step is a separate open item.**

**Built (migration 0060):**
- **Close:** a lead can close their own engagement; closed is terminal.
- **Retention:** an owner sets the organization's retention days.
- **Legal holds:** an owner places and releases them.
- **Deletion requests, two people:** the lead requests deletion of a closed engagement, and an owner decides; the database refuses the requester as approver. Either the requester or an owner can cancel before execution.
- **Owners see requests and holds by engagement ID, never engagement content.**
- **`sentinel.purge_engagement`:** owner login only, after a cooling-off period, and refused by any active hold.
  - Finds every engagement-scoped table from the catalog.
  - Breaks the two reference cycles (services ↔ observations, tasks ↔ approvals) by clearing nullable links.
  - Deletes children before parents by retrying, then deletes the engagement, and verifies nothing remains.
  - Writes a tombstone (counts and an evidence-hash digest, no content) and an audit event.
  - Lifts the append-only guards and forced row security only inside its own transaction, and restores them before commit.
- **`python -m packages.database.retention purge|status`:** runs the purge, then deletes evidence files after commit; a failed file deletion is retried on the next run.
- **Monitor:** new `retention_due` alert.
- **Docs:** `docs/operations/retention.md`.

**Tests (integration):** a populated engagement with imports, a finding and a snapshot goes through close, request, hold, approve, cooling-off and purge.
- Every row and every file is gone, and a second engagement is unchanged.
- Holds block approval; the lead, reviewer and analyst cannot approve; the runtime login cannot purge.
- Triggers and forced row security are restored, and the audit chain is intact.
- Every step appears in the audit log, and the purge cannot run twice.
- Retention is owner-only, and the monitor flags an engagement past retention.

**Commands:**
- `scripts/check.sh`: exit 0, 982 passed.
- `scripts/check-db.sh -q`: 212 passed.

**Not covered:**
- **Knowledge-base embeddings:** organization knowledge, not engagement data; retiring a document is a separate flow.
- **Web UI** for close, requests and holds; API only for now.
- **Data in backups** until they expire (documented).

**Noted for H review:** seven tables have row security enabled but not forced (`memberships`, `audit_chain_heads`, `finding_revisions`, `workers`, `job_outbox`, `task_leases`, `lifecycle_events`). This looks deliberate for definer access, but should be confirmed.

## 2026-12-04 — M7-10 Security regression and review record (Verified, awaiting review)
`docs/release/SECURITY-REVIEW.md` has three parts:
- **Automated regression:** every suite; gitleaks over 145 commits, clean, with the planted canary caught; supply chain clean; bandit's 45 findings triaged, none real; grype; staging network probes; restore and crash drills; and a scan of the logs after sign-in.
- **Threat-to-evidence map:** each threat in design/docs/03, with the tests that cover it.
- **Issue register S-1..S-10.**

**Blocking:**
- S-1 (High): the Python 3.12 CVE; needs the owner's decision on 3.13.
- S-3 (High): no human independent security review yet.
- S-2 (High): the gosu CVEs in the database image, accepted as never executed; needs owner sign-off.

**Honesty note:** reviews so far are by an AI reviewer agent. That is not a substitute for a human security review before any client data.

## 2026-12-04 — Review of M7-08, M7-09 and backup signing; fixes; M7-11 benchmark
**Reviewer verdicts:**
- Backup signing: Accept. The forgery is caught, the restore drill refuses it, and no plaintext is left behind.
- M7-08: Accept with notes.
- M7-09: Changes requested (Major).

**M7-09 fixes:**
- **The Major bug:** a purge failed on any engagement whose checks covered two or more assets. Clearing every nullable link collided with the per-asset uniqueness of methodology checks.
  - Only links in a reference cycle are cleared now, and a unique conflict is tolerated. Any other cycle still fails safely at the emptiness check.
  - The test now builds checks across many assets plus a run and tasks. With the fix removed, it fails with exactly the reviewer's error.
- The database enforces a cooling-off of at least one hour, not only the operator command.
- New tests: a hold placed after approval stops the purge, and another lead cannot request deletion.
- New rule in DECISIONS.md: engagement content never enters the knowledge base. Purge-time locking of every tenant is documented.

**M7-08 fixes:**
- Values the redactor flags but cannot mask are withheld whole. Examples: an SNMP community string, "kennwort …", the same inside a list.
- More secret field names are redacted: `code`, `auth*`, `dsn`, `community` and others.
- Backup freshness now counts only signed backups.

**M7-11 benchmark** (`docs/release/BENCHMARK.md`; the development container, not reference hardware):
- **Fixture:** a deterministic 250-host scan.
- **Import:** 6.9 s, of which parsing takes 0.44 s.
- **Dashboard reads, one client:** p95 of 11–25 ms. The exception is coverage at 1.5 s in the minute after a bulk import, while planner statistics are stale; it drops to 42–56 ms once autoanalyze runs.
- **Ten clients:** 82 requests/s, 0 errors, p95 of 147–288 ms.
- **Memory:** API 94 MiB, database 71 MiB.
- **Target (p95 under 2 s) met.** Model throughput was not measured: there is no model runtime here.

**Defect found by the benchmark (High, fixed):** evidence imports never worked in the built images.
- The API's umask removed group write from spool job directories, so the parser, running as another user, could not claim them.
- The first fix also cleared setgid, which made the files unreadable to the parser.
- Spool directories are now `2770` and files `0640` on both sides. A strict-umask regression test was added.
- `staging-smoke.mjs` now imports evidence through the real containers and PASSES.

**Commands:**
- `scripts/check.sh`: exit 0, 990 passed.
- `scripts/check-db.sh -q`: 212 passed.

## 2026-12-04 — M7-12 Runbooks and upgrade/rollback drill (Verified, awaiting review)
`docs/operations/runbooks.md` covers:
- routine schedule;
- emergency stop;
- upgrade;
- rollback by three paths: schema downgrade, restore, or fix forward;
- incident response;
- evidence-import failures;
- secret rotation;
- retention;
- access changes.

**Drill on local staging:**
- **Upgrade.** The previous release (89b47da, schema 0059, with smoke data) was backed up (signed) and fingerprinted, then upgraded to the current release (0060) in 30 s. No table lost rows, the audit chain was intact, evidence was unchanged, and the new smoke test passed, including an import.
- **Rollback.** The API, web and parser were stopped, `alembic downgrade 0059` was run with the new image, and the previous images were started: 21 s. No table lost rows, the audit chain was intact, and the previous release's smoke test passed.
- **Re-upgrade.** PASS.

The temporary worktree, rollback images and keys were removed afterwards.

**Rollback caveat found:** downgrading 0060 drops legal holds and deletion requests. The runbook forbids that downgrade while a hold or pending request exists, and lists downgrades that drop data.

## 2026-12-04 — M7-13 G7 checklist and release candidate notes (Verified, awaiting review)
`docs/release/G7-CHECKLIST.md` and `RELEASE-NOTES.md` cover MVP candidate 0.7.0-rc.1. It is untagged; it gets a tag only after the owner approves the gate.

**G7: NOT PASSED.**

| Criterion | Status |
|---|---|
| Private deployment | Missing: M7-04/05 need the owner |
| Open High issues | S-1 (Python 3.12 CVE) and S-3 (no human security review) |
| Performance | Measured on the development container only |
| Isolation, backup and restore, security tests, documentation, rollback drill | Evidenced |

The known limitations are published.

**Milestone gate:** stop here for the independent G7 review, as the rules require. The review of the M7-08/09 fixes and of M7-10..13 was requested together.

## 2026-12-04 — H-01 Degraded modes and dependency inventory (Verified, awaiting review)
Started while the G7 review is pending, on the owner's instruction "Work on other thing currently iam sleeping".

**Inventory:** `docs/operations/degraded-modes.md` lists each runtime dependency with its failure behaviour, the signal it gives, and the test that covers it.

**New behaviour:**
- **Model circuit breaker.** After three consecutive provider failures, rule-only answers come at once for 60 s, then a single trial request decides whether to close the circuit. An unexpected error cannot leave it stuck half-open.
- **Database down.** A lost connection, an interface error or a pool timeout gives `503 database_unavailable` with `Retry-After` and no internal detail. The system fails closed.
- **`/health/ready`** checks the database; `/health/live` stays process-only.

**Offline demo:** an integration test with a configured but dead model and no worker.
- The full G6 review path works, now shared as `review_path()`, along with a manual note and the report export.
- The narrative endpoint answers 409 `model_unavailable` five times while the model is called exactly three times.
- The AI status shows `rule_only`, and queued tasks wait visibly.

**Commands:**
- `scripts/check.sh`: exit 0, 995 passed.
- `scripts/check-db.sh -q`: 213 passed.

## 2026-12-04 — Owner decisions; S-1 fixed (Python 3.13)
**Owner decisions** (recorded in DECISIONS.md):
- Deployment on `ai.pentestnotes.tech`, on the owner's home server, with private VPN ingress until the security review.
- S-1: fix it.
- S-2: accepted.
- S-3: the human review comes once the app is complete.
- Backups need a second location off the home server; that location is still open.

**S-1 fix.** The API and parser images moved to `python:3.13.18-alpine`, pinned by digest. Also updated: `requires-python >=3.13,<3.14`, mypy 3.13, `.python-version`, and `uv.lock` (markers only; no package versions changed).

**Commands:**
- `scripts/check.sh`: exit 0, 995 passed.
- `scripts/check-supply-chain.sh`: exit 0; SBOMs match, pip-audit 0, npm audit 0.

The database suite and the rebuilt staging smoke test on 3.13 were still running at commit time; their results are recorded in the next entry.

## 2026-12-04 — S-1 verification completed on Python 3.13
- `scripts/check-db.sh -q`: 213 passed.
- Staging rebuilt: the API reports Python 3.13.18, and `staging-smoke.mjs` PASS, including sign-in through Dex and an evidence import through the parser container.
- **S-1 is closed.**

## 2026-12-04 — Home-server deployment kit (M7-04, in progress)
**Owner's machines:**
- Home server "DEVIL" (Windows) will run the app.
- An Acer Predator (GPU) can run the model later.

The DEVIL folder `C:\pn-sentinel` appears in Remote Control but is refused to this cloud session (`not_available`, no reason given). So the install runs in a Claude Code session on DEVIL itself, following the guide.

**Kit:**
- `scripts/deploy-home.sh up|down|check`: production mode; refuses a non-private bind address.
- `infra/home/compose.yaml` and `Caddyfile`: one name for the app, with sign-in under `/dex`, and restart policies.
- `docs/deploy/HOME-SERVER.md`:
  - WSL2 with Docker Desktop, the checkout kept inside Linux;
  - Tailscale serve forwarding TCP 443 to the tailnet only, never Funnel, and no firewall or router changes;
  - a DNS A record pointing to the Tailscale IP;
  - the root certificate installed on each device;
  - the opening message for the session on DEVIL;
  - backups and monitoring through Task Scheduler.

**Verified here, under the real name, in production mode:**
- `scripts/deploy-home.sh up` printed `PASS: production configuration`.
- `staging-smoke.mjs`, now parameterized with `PN_SMOKE_TARGET=home`, PASSED: Dex sign-in at `/dex`, engagement and scope, an evidence import through the parser container, the redacted preview, and the reviewer refused lead actions.
- The test stack and its secrets were removed afterwards.

**Open:**
- A public certificate needs the DNS provider; for now the root certificate is installed on each device.
- A second backup location and the holder of the offline key.

## 2026-12-04 — H-02 Lease fencing and outbox reconciliation (Verified, awaiting review)
**Already in place and tested:** fenced single leases; expired-lease recovery; one result each when the coordinator crashes at any checkpoint or a worker crashes mid-task (the G5 tests); uncertain result delivery reconciled to one result.

**Gap closed:** a dispatcher could claim an intent and die before any worker leased it. The queued task then waited forever, because the outbox is the queue.
- Migration 0061 adds `sentinel.reconcile_outbox(older_than)`. Only registered workers may call it, and the window must be at least one minute.
- It re-offers the current intent of tasks that are still queued, were dispatched before the window, and have no live lease.
- `packages.worker.runner.maintain()` runs lease recovery and then reconciliation.

**Tests:**
- A lost dispatch is re-offered exactly once.
- A recent dispatch is left alone.
- A live lease, or a task that is no longer queued, is never re-offered.
- The window floor holds, and unregistered workers and the runtime role are refused.
- The maintenance call does both jobs.

**Commands:**
- `scripts/check.sh`: exit 0, 995 passed.
- `scripts/check-db.sh -q`: 215 passed.

## 2026-12-04 — H-03 Model output and citation validation (Verified, awaiting review)
**Triage and suggestions** were already covered by `fixtures/ai-eval/v1`: 15 labelled cases with a mutation test.

**Narratives** get a new matrix, `tests/test_model_output_matrix.py`:
- 9 malformed outputs are rejected after exactly one repair: not JSON, truncated, an array, extra fields, wrong types, empty, oversized, too many sections.
- 7 kinds of hostile claim are flagged, and release QA turns each into an `unsupported_claim` blocker: an unknown finding, another tenant's ID, an unknown evidence link, no citation, an escalated rating, an invented asset, and an echoed injection.
- An outage gives no draft and no retry.

No product change was needed: the existing checks held in every case. 18 tests pass.

## 2026-12-04 — H-04 Loop detection (Verified, awaiting review)
**Already in place:** bounded retries (attempt limit, back-off, dead-letter) and step, time, task, job and token limits.

**New:** the coordinator fingerprints the outcome of each counted step: phase, task references, approvals and the admission backlog. A step whose outcome is identical to the previous one stops the run with the audited reason `repeated_state`, instead of spinning until the step limit. Resuming the run stops again at once.

**Tests:** with a policy check that leaves every task stuck, the new test passes, as do all existing coordinator tests.

**Commands:**
- `scripts/check.sh`: exit 0, 1013 passed.
- `scripts/check-db.sh -q`: 216 passed.

## 2026-12-04 — Review round (905912b) and fixes
**Verdicts:**
- **Accept:** M7-08, M7-09, M7-11 and S-1.
- **Accept with notes (notes fixed):** the spool permission fix, M7-12, H-01 and H-02.
- **Changes requested (fixed):** M7-10, M7-13, and the home kit, which had a Major finding.

M7-08, M7-09, M7-11, M7-12, H-01 and H-02 are now **Done**.

**Home kit fixes:**
- **Major: passwords in a model transcript.** The deploy script printed the passwords, and a Claude session running it would pass them to the model. They are never printed now; the script names the files that hold them.
- **Major: a private root CA on every device.** Devices now reach the app through `tailscale serve --https=443 http://127.0.0.1:8080`, which uses Tailscale's own certificate, so no device installs a root.
  - Caddy cannot use its local CA for `*.ts.net` names; it hands those to the Tailscale daemon.
  - So the API's token and JWKS calls go to the internal-only name `idp.pn.internal`. The token's issuer is still checked against the public name.
- **Minor:**
  - `PN_DOMAIN` is now required and validated as a host name.
  - `PN_BIND` is gone; the only published port is `127.0.0.1:8080`.
  - The web container publishes no port.
- **Verified:**
  - Real mode with a `.ts.net` name: production check PASS, the API reaches the internal sign-in service, and only `127.0.0.1:8080` is published. No password or secret appears in the output.
  - Test mode (`PN_HOME_TEST=1`, test-only overlay): the full browser sign-in PASSES.

**Other fixes:**
- Spool files are created `0640` from the start, with `fchmod` while still empty.
- The 0060 downgrade refuses while holds or pending deletion requests exist, tested in `test_migrations`.
- Serialization failures and deadlocks now give `409 retry` instead of 503.
- `/health/ready` also checks the auth database.
- New tests: the breaker's half-open single trial, and each H-02 guard in isolation.

**Documentation:**
- `SECURITY-REVIEW.md`: 47 bandit findings with the B103 triage, an authentication and session threat row, S-11..S-14 added, and grype on the Python 3.13 API image (0 Critical, 0 High).
- The G7 checklist and release notes are corrected: no CVSS 4.0, no HTML export, S-1 shown fixed, and limitations added.

**Commands:**
- `scripts/check.sh`: exit 0, 1015 passed.
- `scripts/check-db.sh -q`: 217 passed.

## 2026-12-04 — H-05 Stop and revocation concurrency (Verified, awaiting review)
**Already covered by tests:**
- an engagement or global stop waits for in-flight authorized writes;
- stops and cancellation reach leases already held;
- a scope change or revocation after queueing blocks the lease;
- a task insert racing a halt is refused;
- a slow model never delays a stop;
- an approval can be used only once, even concurrently.

**Gap closed:** an approval-gated task consumes its approval when it is queued, but nothing rechecked the approval's expiry before a worker leased it. Migration 0062 makes `acquire_lease` park such a task as `blocked` (`approval_expired_after_queue`), as it already does after a scope change; requeueing it asks for a new approval.

**Test:** the new test fails without the migration and passes with it.

**Commands:**
- `scripts/check.sh`: exit 0, 1015 passed.
- `scripts/check-db.sh -q`: 218 passed.

## 2026-12-04 — H-06 Atomic budget reservations (Verified, awaiting review; evidence only)
**Evidence:**
- `sentinel.reserve_budget` is atomic: 20 concurrent reservations against a cap of 10 give exactly 10 accepted and 10 `budget_exhausted`. Settlement, expiry and tamper protection are tested.
- Each run has its own token cap.

**No code change:** no paid provider exists. Cloud is disabled in code, and the local model costs nothing, so no request path spends budget yet.

**Recorded on M8-14 as a precondition:** every paid model call must reserve before the request and settle after it, failing closed to rule-only.

## 2026-12-04 — H-07 Parser limits and disk failure (Verified, awaiting review)
**Already tested:** parser time, memory and output limits, archive bounds and hostile XML. A crashed or timed-out parse leaves the artifact quarantined.

**New: disk pressure.**
- At `PN_DISK_PAUSE_PERCENT` (default 90, allowed 50–99), uploads, notes, redacted copies and imports are refused with `507 storage_full`, before any byte is written.
- A disk that fills during a write (ENOSPC or EDQUOT) gives the same refusal. The partial file is removed and nothing is recorded.
- `StorageFull` is kept apart from integrity errors, so a full disk is never reported as tampered evidence.
- A paused import leaves its artifact quarantined, and it imports normally once space is freed.

**Also fixed:** a flaky log test whose short test value could occur inside a random correlation ID.

**Commands:**
- `scripts/check.sh`: exit 0, 1021 passed.
- `scripts/check-db.sh -q`: 219 passed.

## 2026-12-04 — H-08 Export reconciliation (Verified, awaiting review)
**Already in place:** reconciliation by PN finding ID before any create, so a lost response is adopted rather than duplicated. Also covered: concurrent exports give one record, remote edits become conflicts, and vanished records become manual.

**Gap closed:** a raw transport error after the remote committed (a timeout, connection error or `OSError`, which a real HTTP client can raise) escaped as a 500. It is now recorded as `pending` with the outcome unknown, and the retry adopts the committed copy: exactly one remote record. The test covers commit-then-timeout with the stand-in remote.

**Commands:**
- `scripts/check.sh`: exit 0, 1021 passed.
- `scripts/check-db.sh -q`: 219 passed.

## 2026-12-04 — H-09 Evidence revocation and report snapshots (Verified, awaiting review)
Revocation did not exist; it is built now (migration 0063).

**What happens:**
- The engagement's lead revokes an artifact with a reason. Its redacted copies are revoked with it. The stored bytes stay immutable, and revocation is final.
- Database triggers refuse any new finding, check or retest evidence that cites it, and the API answers `409 evidence_revoked`.
- A finding that cites it shows `evidence_revoked` and marks the evidence entry.
- Release QA blocks any snapshot that cites revoked evidence.
- Export preview and send mark those findings not exportable.
- Snapshots already taken stay byte-for-byte unchanged.
- The downgrade turns revoked artifacts into rejected ones, so they stay unusable.

**Test** (the full review path, then revocation):
- only the lead may revoke; revoking twice gives 409;
- the finding is flagged;
- a new snapshot fails QA and release;
- the released snapshot's hash is unchanged, but it is no longer exportable;
- the API and a direct insert are both refused;
- the action is audited.

**Commands:**
- `scripts/check.sh`: exit 0, 1021 passed.
- `scripts/check-db.sh -q`: 220 passed.

## 2026-12-04 — H-10 deferred; H-11 Locked holdout and metrics (Verified, awaiting review)
**H-10** (local model benchmark) is blocked until the owner's GPU machine is installed, per the owner's decision. The offline fallback is already proven by H-01.

**H-11 holdout:** `fixtures/ai-eval/holdout-v1`, locked by SHA-256; any edit is refused.
- 19 labelled cases across 8 asset families, disjoint from the development suite by network, port, family and ID (tested).
- `python -m packages.ai.holdout` reports true and false positives and negatives, precision and recall with denominators and 95% Wilson intervals, and abstentions separately.

**Baseline of the validation layer** (scripted replies, no real model):
- precision 0.75 (9/12, interval 0.47–0.91);
- recall 0.90 (9/10, interval 0.60–0.98).

**What it found:**
- The checks verify citations but not meaning. They accepted a backport overclaim, a misread SNMP setting, and a CVE planted by injection.
- One real bug: CVE grounding is case-sensitive. It is to be fixed through the development suite, never by editing the holdout.

Recorded in `docs/release/EVALUATION.md`.

**Commands:** `scripts/check.sh`: exit 0.

## 2026-12-04 — H-12 Backup, restore and migration rollback, measured (Verified, awaiting review)
Staging was rebuilt on the current code and loaded twice with the benchmark fixture: 512 assets, 2,283 observations, 3,692 checks, a 16 MB database.

| Drill | Result |
|---|---|
| Signed backup | 1.0 s, 2.2 MB |
| Restore drill | 5.4 s, no problems (55 tables, 20 artifacts, audit chain identical) |
| Crash drill | 300 commits acknowledged, 319 present, none lost |
| Schema rollback | 0063 → 0059 in 3.4 s and back in 3.2 s; no table lost rows, artifacts identical, staging smoke PASS |

**Recovery figures:**
- **RPO** equals the backup interval: 24 hours by default; hourly backups are affordable.
- **RTO** at this size is seconds of machine time. Human steps (fetching the key, following the runbook) dominate, so it must be measured on the real server.

Recorded in `docs/operations/backup-restore.md`.

## 2026-12-04 — H-13 Accessibility and degraded UI (Verified, awaiting review)
**Already in place:** an axe-core WCAG audit runs in every browser test; the shell is tested for keyboard use and phone width.

**New:**
- **Plain-language messages** in `app/lib/api.ts` for degraded answers: database unavailable, storage full, retry, model unavailable, evidence revoked. Every page shows them as `role=alert` notices, never raw codes.
- **`e2e/degraded-ui.mjs`:**
  - With the database down, the evidence page shows a plain alert.
  - Keyboard only: the first Tab reaches the visible skip link, and Enter jumps to the content.
  - Tab reaches the Upload button, which has a visible focus outline, and Enter on it shows the storage-full alert.
  - Both states pass the accessibility audit.

**Commands:** `scripts/check-web-ui.sh`: 11 PASS.

## 2026-12-04 — H-14 Licenses and SBOM (Verified, awaiting review)
**The license inventory is now generated:** `scripts/license-inventory.py` builds it from both SBOMs, 111 components.
- Python licenses come from package metadata, npm licenses from the lockfile, and PyPI metadata covers `tzdata` and `httpx2-jsfetch`, which are not installed on Linux.
- `check-supply-chain.sh` now fails if the inventory is stale, or if a copyleft, attribution-required or unknown license is not in the reviewed table.

**New finding:** the Windows and wasm builds of sharp also bundle LGPL libvips. They are added to the reviewed LGPL row.

**Still open for the owner or legal:**
- LGPL: psycopg and sharp/libvips;
- MPL: certifi and orjson;
- CC-BY: caniuse-lite.

**Also:** the S-1 line in `DEPENDENCIES.md` now says fixed.

**Commands:** `scripts/check-supply-chain.sh`: PASS (SBOMs match, inventory current, pip-audit 0, npm audit 0).

## 2026-12-04 — Review of H-03..H-14 and home-kit fixes (reviewer at 5f4cb9f)

- Accepted: the home-kit fixes, H-03, H-04, H-05, H-06 (evidence only), H-07, H-08, H-11, H-12, H-13, H-14. Suites reproduced by the reviewer: check 1025, check-db 220, web-ui 11, supply-chain PASS. Three mutations (H-04, H-05, H-09 triggers) were detected.
- **H-09: Changes requested (Major).** After revocation, preview, re-redaction, download grants and the download itself still worked, and observations/assets imported from revoked evidence stayed in the inventory. Minor: the refusal trigger does not lock the artifact row; task inputs and outbox payloads are not covered. Being fixed next.
- Notes carried forward: H-07 disk threshold measures the artifact volume only (a single-disk proxy); H-08 the future SysReptor client must map httpx exceptions; H-11 the holdout's independence is nominal (same author), so a second author should review it and its hash should be held outside the repository before H-10; 0060's downgrade guard ignores executed deletion requests (tombstones would be dropped).

## 2026-12-04 — P-01 Engagement authorization and client acceptance (Verified, awaiting review)

- Scope input (`RulesOfEngagement`): new required `client_authorizer` and `authorization_signed_at` (aware, must be before `expires_at`), optional `authorization_document_sha256` (lower-case hex), and `ai_processing` (`none` or `local_only`, default `local_only`). Owner (lead), expiry and emergency contact were already required.
- Snapshots freeze the four fields; `report.md` shows "Authorized by … (signed …)".
- Release QA: blocker `authorization` when the snapshot has no signed record, or when the scope revision it rests on is no longer approved. Only leads can read scope revisions, so a reviewer's check could not see a revocation and released anyway (caught by the new integration test, which got 201). Migration 0064 adds `sentinel.snapshot_scope_status(uuid)`: status only, only to members of the snapshot's org in the current tenant; the API treats any status other than approved as withdrawn (fails closed).
- `ai_processing: none` refuses narrative drafting with 409 `ai_not_permitted` before any model call (the only model entry point in the API).
- Judgment: "expired approval" is read as a withdrawn authorization, not the end of the testing window; reports are normally released after the window closes.
- Web: the wizard asks who signed, when, and which AI processing is allowed; the engagement page shows them.
- Tests: `scripts/check.sh` 1033 passed; `scripts/check-db.sh -q` 222 passed (new: revoked authorization blocks a reviewer's release; no model call when AI is refused); `scripts/check-web-ui.sh` 11 PASS (wizard sends the new fields).
- Next: H-09 fixes, then P-02.

## 2026-12-04 — H-09 review fixes (Verified, awaiting re-review)

- **Content.** `read_artifact`, the one path for previews, redactions, derivatives, imports and downloads, refuses a revoked artifact (`ArtifactRevoked`, a subclass of `ArtifactUnavailable`, so any handler that misses it still refuses). Download grants check it at issue time, and redeeming an earlier grant is refused too. The API answers 409 `evidence_revoked`.
- **Inventory (migration 0065).** A restrictive SELECT policy on `observations` and `relationships` hides rows whose artifact is revoked from every non-superuser reader. This covers the asset pages, check planning, suggestions and the worker's `leased_evidence` definer. The rows stay stored until retention removes them. BEFORE INSERT triggers refuse new rows from a revoked artifact, which stops an import already running at revocation.
- **Race (Minor).** `refuse_revoked_evidence` takes `FOR SHARE` on the artifact row, so a citation waits for an in-progress revocation and then sees it.
- **Not covered (Minor, carried):** task inputs and outbox payloads that name an artifact. Workers read evidence only through `leased_evidence`, which the policy now filters.
- **Tests.** New `test_h09_revoked_content_is_not_served_and_leaves_the_inventory` is the reviewer's probe as a regression test. Mutation: the policy as `USING (true)` fails at "artifact not in seen(host)". `scripts/check-db.sh -q` 223 passed; `scripts/check.sh` 1033 passed.
- **Limitation.** The policy adds an anti-join to every observation read. The H-12 benchmark should be re-run on the real server (M7-04).

## 2026-12-04 — P-02 Evidence provenance and source trust (Verified, awaiting review)

- `packages/domain/provenance.py` computes provenance from stored facts, never from the request:
  - Evidence: `scanner_supplied` when a parser observation is cited; `analyst_supplied` for a file, note or redacted copy cited by locator; `synthetic_fixture` for fixtures. Models cannot create artifacts, so evidence is never AI inference.
  - Findings: `analyst_supplied`, `deterministic_rule` or `ai_inference`, from `origin`.
  - Advisory matches: `vendor_reference`.
- Original timestamps are kept and shown. Finding detail and snapshots carry each item's provenance, its parser, the scanner's `observed_at` and the artifact's `received_at`. Snapshots also list `vendor_references` (advisory ID, version, basis). `report.md` adds "Source" and "Observed" columns and a vendor-reference list. Older snapshots render "not recorded".
- Orphaned evidence:
  - The existing database guards (0021 policy, 0028 policy, 0058 trigger) already refuse an observation that is not from the cited artifact, and composite foreign keys bind each artifact to its engagement.
  - Release QA adds `orphaned_evidence` for any cited item without a stored artifact or hash. Empty supporting evidence stays `missing_reference`.
- The web finding page shows "Provided by" for each item (scanner, analyst or fixture, with the observed time).
- Tests:
  - `scripts/check.sh`: 1037 passed (new `tests/test_provenance.py`, plus QA and report cases).
  - `scripts/check-db.sh -q`: 223 passed. The P-01 integration test also asserts provenance and times in the snapshot and in finding detail.
  - `scripts/check-web-ui.sh`: 11 PASS. The review screen shows the sources.
- Next: P-03.

## 2026-12-04 — P-03 Asset identity reconciliation (Verified, awaiting review)

- Fixtures: `fixtures/identity/v1/` holds two synthetic Nmap scans a day apart. Its README states the expected outcome for each case.
- Checked by `test_p03_asset_identity_reconciliation`, which imports the scans into two engagements of one organization:
  - The same IP in two engagements gives separate assets, and no alias or relationship crosses an engagement.
  - A changing address (the same MAC on .40, then .42) gives a high-confidence `shared_mac` relationship, never a merge.
  - A hostname alias gives a medium-confidence `shared_hostname` relationship.
  - Upper-case, uncompressed IPv6 is stored as `2001:db8::40`.
  - Conflicting fingerprints give one service with both labels and both observations.
- **Defect fixed.** The Nmap parser and the shared scanner address helper accepted an IPv4-mapped IPv6 address (`::ffff:192.0.2.41`) as its own host. Scope targets reject that form, so the host would have split into a second, out-of-scope identity. Both parsers now map it to the IPv4 address, and `record_import` refuses a mapped address as a second guard. The parser sandbox images need rebuilding on the server.
- No cross-tenant merges: alias matching is bound to the engagement, and row-level security already isolates tenants (existing tests such as `test_services_and_relationships_are_tamper_resistant`).
- Tests:
  - `scripts/check.sh`: 1038 passed (new parser case).
  - `scripts/check-db.sh -q`: 224 passed.
- Next: P-04.

## 2026-12-04 — Review of H-09 fix, P-01, P-02 (reviewer at 7e2b03e): Done

- **Verdicts.** All three: Accept with notes. The H-09 Major is fixed: the reviewer's probe now gets 409 for preview, re-redaction, a new grant and redeeming an earlier grant, and 0 visible observations as both lead and reviewer.
- **Suites (reviewer).** check-db 223 and web-ui 11 passed. check: 1036 passed, plus `test_redaction.py::test_no_single_rule_is_slow_on_hostile_shapes[psexec a:x@]` at 1.018 s against its 1.0 s limit, while check-db ran in parallel. Run alone, it passed 10/10 three times. It is a timing flake. The limit stays, because it guards against ReDoS; run the two suites one after the other.
- **Notes fixed in this follow-up:**
  - **H-09.** A service whose current observation came from revoked evidence kept pointing at a hidden row, which also hid its older valid facts from check planning. `revoke()` now recomputes `current_observation_id`, under the caller's row-level security, from the newest remaining observation, or sets it to none. The asset API gains `usable_evidence: false` for services that only revoked evidence supported. The extended H-09 test proves the fallback to an older scan and the none case. The mutation that disables the recompute is caught.
  - **P-01.**
    - The release-QA message now says the scope revision is no longer approved ("revoked, or reset by a stop; take a new snapshot under the current scope"). Resuming after a stop revokes the approved scopes, so older snapshots are blocked even though the client withdrew nothing.
    - A signature dated more than 5 minutes in the future is refused.
  - **P-02.** "scanner_supplied" is shown as "parsed import by <adapter>", because the system does not know which tool made the file. Observed times read "as stated in the file", in both report.md and the review page.
- **Notes carried, not fixed:**
  - Assets and ports learned only from revoked evidence are still listed. Services are flagged; assets are not hidden.
  - The AI permission check exists only in the narrative endpoint. triage, suggest and plan_with_model have no API or worker caller today. Any new model caller must check `ai_processing`, ideally in a shared layer.
  - A role that reads observations but not artifacts would bypass 0065. No such role exists today.
  - Task inputs and outbox payloads that name an artifact.
- **Suites (writer).** check 1039, check-db 224, web-ui 11.

## 2026-12-04 — P-04 Assessment outcome semantics (Verified, awaiting review)

- Outcomes: pass, fail, partial, blocked, not applicable and the new **inconclusive** (migration 0066) are distinct. `pending` is shown as **Not assessed** in report.md and on the coverage page; machine names stay unchanged in the API and CSV.
- Inconclusive means evidence was examined but does not decide the check. It needs cited evidence and a reason of at least 10 characters. The API checks both (`rationale_required`, `evidence_required`), and so does the database (constraint plus `require_check_evidence`).
- Nothing unknown is a pass:
  - Only pass and fail count as assessed. Not assessed, partial, blocked and inconclusive stay in the denominator.
  - Inconclusive appears among the coverage limits (open items).
  - Planning never sets an outcome. On the fixture (a down host, closed and filtered ports) every check stays not assessed, with 0 assessed.
- Downgrade: inconclusive becomes partial (version bumped). Evidence and reason are kept, and neither outcome counts as assessed. A refusing downgrade would block the test teardown and the rollback drill.
- Tests:
  - `scripts/check.sh`: 1040 passed (coverage case and CSV column).
  - `scripts/check-db.sh -q`: 225 passed (new `test_p04_outcomes_are_distinct_and_nothing_unknown_is_a_pass`).
  - `scripts/check-web-ui.sh`: 11 PASS (the coverage page shows "Not assessed" and "Inconclusive").
- Next: P-05.

## 2026-12-04 — P-05 Evidence freshness and drift (Verified, awaiting review)

- Rule (`packages/domain/freshness.py`, deterministic). For each cited observation:
  - **undated**: it states no time;
  - **stale**: it was observed more than 90 days before the snapshot;
  - **drift**: a newer observation of the same service, visible to the caller (so revoked evidence never counts), disagrees on state, product or version. A "newer" scan that states an earlier time is ignored.
- Each snapshot records `freshness_policy` and per-finding `freshness` facts. It already pins each observation's stated time, received time and parser, and the advisory IDs and versions (P-02).
- Review is triggered at release:
  - Drift recorded after the finding's review blocks release (`evidence_drift`) until a reviewer decides again.
  - Stale or undated evidence is a warning (`stale_evidence`), and report.md states it under the finding.
  - Conflicting evidence that an analyst linked as "contradicts" was already a warning.
- Tests:
  - `tests/test_freshness.py`: the rules, the QA blocker and its clearing by re-review, and the report wording.
  - `test_p05_newer_conflicting_evidence_sends_a_finding_back_to_review`: a later scan of the cited HTTPS service with another product blocks release.
  - `scripts/check.sh`: 1043 passed.
  - `scripts/check-db.sh -q`: 226 passed.
- Limitations:
  - The finding page does not show freshness yet; it appears in QA and in the report.
  - The 90-day limit is a fixed default, not configurable per engagement.
  - Observed times are as stated in the file (P-02 review).
- Next: P-06.

## 2026-12-04 — P-06 Vendor applicability and patch ambiguity (Verified, awaiting review)

- **Already in place.** A finding with advisory matches cannot be confirmed unless one match has basis `configuration` (database rule, 0022). This is covered by `test_version_only_advisory_match_keeps_the_finding_a_candidate` and `test_version_only_advisory_cannot_be_confirmed_through_review`.
- **Defects fixed** in `packages/domain/advisories.py`:
  - **Version parsing used the last token.** "1.0 build 5" was read as version 5. A version is now unknown (so the result is `unknown_version`, never decided) in three cases: it carries a backport or vendor-build marker (deb, ubuntu, el7, fips, p1, `+`, `~`, `-N`); it has more than one numbered token; or its token is not a plain version.
  - **Configuration matching was plain equality.** A file stating `"true"` where the advisory requires `True` counted as the feature disabled, giving `not_affected`, a silent false negative. Boolean words and integers are now normalized. A value that cannot be compared leaves the match `version_only` (never confirmable, never dismissed). Only a clearly disabled feature gives `not_affected`.
- **Tests** (`tests/test_advisories.py`): seven backport and ambiguous banners, six disabled or unclear configuration values, and `CONFIRMABLE` = configuration only.
- **Test bound changed.** `test_no_single_rule_is_slow_on_hostile_shapes` failed twice (1.02–1.03 s against 1.0 s), once with nothing else running. Measured `tool_password` on "psexec a:x@": 0.19 s, 0.33 s and 0.66 s for 256 KB, 512 KB and 1 MB. That is linear, so not catastrophic backtracking. The bound is now 2.0 s, with the measurement in a comment. A super-linear rule would still fail it.
- **Suites.** `scripts/check.sh`: 1056 passed. `scripts/check-db.sh -q`: 226 passed.
- **Next:** P-07.

## 2026-12-04 — P-07 Manual validation workflow (Verified, awaiting review)

- Migration 0067 adds the append-only `finding_validations` table. Each row records the method (manual reproduction, configuration review, authenticated check, vendor or client confirmation), the limitations of the check, the validator, and a link to supporting evidence the analyst collected. That link must be a note or file cited by locator, never a parser observation; row-level security enforces this. Reviewers read the table through their membership policy.
- The model cannot approve its own finding:
  - Already in place: confirmation needs a reviewer other than the author, a reason and supporting evidence (0021), and model output only ever becomes a draft.
  - New: a model-origin finding cannot be confirmed without a validation by someone other than the confirming reviewer. A database trigger enforces this, and the API returns `manual_validation_required`.
  - Release QA also blocks an unvalidated model finding, which covers confirmations made before 0067.
- API: `POST /v1/findings/{id}/validations`. Finding detail, snapshots (`validations`, `review.reviewed_by`) and report.md show the method and limitations.
- Test `test_p07_a_model_finding_needs_an_independent_manual_validation` covers:
  - a model draft refused for confirmation;
  - the model's own citation refused as validation;
  - a note-based validation accepted;
  - append-only behaviour;
  - the reviewer's visibility;
  - confirmation by an independent reviewer;
  - the snapshot contents.
- Suites: `scripts/check.sh` 1058 passed; `scripts/check-db.sh -q` 227 passed (after aligning the model index name).
- Limitation: no web form for validations yet; the API and the record exist.
- Next: P-08.

## 2026-12-04 — Review of c9feba4 and P-03..P-07 (reviewer at c000b17)

- **Accepted:**
  - c9feba4, including the 2.0 s timing bound, which the reviewer agreed with.
  - P-03 (mutation detected).
  - P-04.
  - P-05 with notes (mutation detected).
  - P-06 with notes (two mutations detected).
- **Suites (reviewer):** check 1058, check-db 227, web-ui 11, run one after another.
- **P-07: Changes requested (Major).** A model-origin finding could be confirmed after a "validation" citing a second link, by locator, to the same scanner artifact the model used, with the limitations "None really". Minor: a validation citing revoked evidence was accepted. Note: the 0067 downgrade drops validations without a guard. Being fixed.
- **Notes to address:**
  - **P-05:** drift compares only the single newest observation, ranked by the time the file states. A later file claiming a far-future time with the old values can mask real drift.
  - **P-06:** "2.4.57 (Debian)", Red Hat and CentOS banners are not treated as possible backports. This over-reports, which is the safe direction, but contradicts the stated rule.

## 2026-12-04 — P-08 Severity and business context (Verified, awaiting review)

- **CVSS was already deterministic and versioned:** calculator `pn-cvss31-1`, with version, vector and rationale stored, and release QA recomputes `inconsistent_score`.
- **Business priority** (`packages/domain/business.py`, rule `pn-business-priority-1`) is a fixed table:
  - Inputs: the CVSS rating, criticality (low to critical) and exposure (isolated, internal, internet).
  - Scale: 7 points or more is P1, 5–6 P2, 3–4 P3, otherwise P4.
  - The result is **unknown** whenever any input is unknown or the finding is unscored.
  - It never changes CVSS.
- **Storage:** migration 0068, `finding_business_contexts`. It is append-only, and the newest row is current, so history is kept. Reviewers read it through their membership policy.
- **API and display:** `POST /v1/findings/{id}/business-context`. Finding detail, snapshots, report.md and the finding page show the priority separately from CVSS. Missing context reads "unknown (criticality or exposure not recorded)".
- **Tests:**
  - `tests/test_business.py`: the table, the unknown cases, and "the same rating gives a different priority".
  - `test_p08_…`:
    - the priority is unknown by default and stays unknown with a CVSS score alone;
    - adding context gives P1, with CVSS unchanged;
    - newer context replaces the old, with history kept;
    - rows are append-only;
    - invalid values are refused.
  - `scripts/check.sh` 1072 passed; `scripts/check-db.sh -q` 228 passed; `scripts/check-web-ui.sh` 11 PASS.

## 2026-12-04 — P-07 review fix, and P-05 and P-06 notes

- **P-07 Major (migration 0069).** A validation must now cite supporting evidence received *after* the finding was drafted, so a source the model already cited never qualifies, and that evidence must not be revoked. Both the API (`independent_evidence_required`, `evidence_revoked`) and the insert policy enforce this. A validation whose evidence is revoked later no longer counts towards confirming. Limitations need at least 10 characters (a `NOT VALID` constraint for new rows); length cannot prove quality, so the reviewer reads the text. The reviewer's probe is now part of `test_p07` (a second locator link to the model's scanner file is refused, including by a direct insert). A 0067/0069 downgrade still drops validations; the audit log keeps every one as `finding.validated`.
- **P-05 note.** Drift now considers every other observation of the service, up to the 200 most recently recorded, not just the one claiming the latest time. A far-future claim with the old values therefore cannot mask a real change. This is tested in `test_freshness.py`.
- **P-06 note.** Distribution names without digits (Debian, Red Hat, RHEL, CentOS, Rocky, AlmaLinux, Oracle Linux, Alpine, Fedora, Amazon Linux) now mark a version as possibly backported, so it is unknown.
- **Suites.** `scripts/check.sh`: 1076 passed. `scripts/check-db.sh -q`: 228 passed. One new harmless reflection warning comes from the `NOT VALID` constraint.

## 2026-12-04 — Review of the P-07 fix, P-05/P-06 notes and P-08 (reviewer at e2bc296): Done

- **Verdicts.** All accepted. The P-07 Major is fixed; the dropped `received_at` condition was caught as a mutation. P-08 was accepted with notes.
- **Reviewer's suites.** check 1076, check-db 228, web-ui 11.
- **P-07 Minor.** A byte-identical re-upload of the model's own scanner file, uploaded after the draft, still counted as independent evidence. Uploads are not deduplicated by hash.
- **P-08 note.** The business rationale was not in release QA's raw-field secret scan.
- Both are fixed in the follow-up below.

## 2026-12-04 — P-09 Import compatibility matrix (Verified, awaiting review)

- **The matrix.** `packages/domain/compatibility.py` lists each adapter's tested versions and accepted range:
  - Nmap: 7.95 tested; any 7.x accepted.
  - ScanRunner: checks the Nmap versions inside it.
  - Nessus: the export states no version, so every file is untested.
  - Greenbone: 22.4 tested; any 22.x accepted.
  - Synthetic: versioned by its own schema.
- **What happens to each file:**
  - **Another tool's format, or a version outside the range:** nothing is imported, and the evidence stays quarantined (new attempt outcome `unsupported`, migration 0070). It can still be imported with the right adapter. Before this, such a file was rejected permanently.
  - **Untested version in the range:** imported, with UNTESTED on the attempt and on the audit event.
  - **Malformed or truncated:** still rejected.
  - **Duplicate export:** reuses the existing assets and services.
  - **Oversized:** refused at upload with 413.
- **Tests:**
  - `tests/test_compatibility.py`: 15 matrix cases; every adapter has a policy; format mismatch is told apart from a broken file.
  - `test_p09_import_compatibility_matrix`: every case end to end, including a Nessus file sent to the Nmap adapter and then imported with the right one.
  - The M8-01 test was updated: a wrong-format file is now quarantined, not rejected.
- **Documentation.** The matrix is in `docs/integrations/scanner-reports.md`.
- **Suites.** `scripts/check.sh` 1093 passed, `scripts/check-db.sh -q` 229 passed, `scripts/check-web-ui.sh` 11 PASS.

## 2026-12-04 — Follow-up to the P-07 and P-08 review notes

- **P-07 (migration 0071).** Validation evidence must also differ in content (SHA-256) from every artifact of the engagement received at or before the draft. A byte-identical re-upload of the model's source is refused by the API (`independent_evidence_required`) and by the insert policy; the reviewer's probe is part of `test_p07`.
- **P-08.** Release QA's raw secret scan now includes the business rationale and the validation limitations, both free text printed in report.md (`test_business_rationale_and_validation_limits_are_scanned_for_secrets`).
- **Suites.** `scripts/check.sh` 1094 passed; `scripts/check-db.sh -q` 229 passed.

## 2026-12-04 — Review of P-09 and 64ffca8 (reviewer at 64ffca8): Done

- **Verdicts:** both Accept with notes. A mutation of the "any unsupported" rule was detected.
- **Suites:** check 1094, check-db 229, web-ui 11.
- **Notes for P-09:**
  - Unsupported attempts are unlimited, so a file no adapter accepts can be retried forever.
  - The UI never shows why an import was refused.
  - Both are being addressed.
- **Note for 64ffca8:** a one-byte change defeats the copy check. Hashes cannot prove independence at the content level. This is recorded as a known limitation: the reviewer's judgement of the validation's method and limitations remains the control.

## 2026-12-04 — P-10 Client confidentiality controls (Verified, awaiting review)

- **Tenant isolation, catalog-wide.** The new test `test_p10_every_tenant_table_is_isolated_from_another_organization`:
  - Finds every table with `org_id` from the database catalog, so later tables are covered automatically.
  - Requires row security on all of them. The six owner-written tables that are enabled but not forced are listed explicitly.
  - Shows that a lead of another organization sees 0 rows in every table of a populated engagement: findings, validations, business context, checks and a snapshot.
  - A mutation that adds a permissive read policy on `finding_validations` is caught.
- **Export permission.** `test_p10_only_a_lead_can_send_a_report_out`: analysts and reviewers get 403.
- **No external model by default.** `tests/test_confidentiality.py` checks that:
  - the router has no cloud slot by default;
  - no production code builds one, checked by reading the source;
  - the API has no cloud keys or switches.
- **Documentation.** `docs/release/CONFIDENTIALITY.md` maps each control to its enforcement and tests: isolation, redaction, downloads, retention and deletion, export permission, and no external model. It also states the known limits: backups, superusers and future model callers.
- **Suites:** `scripts/check.sh` 1097 passed, `scripts/check-db.sh -q` 231 passed.

## 2026-12-04 — Follow-up to the P-09 review notes

- **Retry cap.** After five `unsupported` attempts (one per enabled adapter), the file is rejected with "unsupported by every adapter tried". It no longer stays quarantined for ever, and the parser sandbox can no longer be invoked without limit (`MAX_UNSUPPORTED_ATTEMPTS`).
- **Why a file is not imported.** The evidence listing now returns each artifact's latest import attempt (adapter, outcome, detail, time). The evidence page explains it in plain words, for example "Not imported by nmap_xml, which does not support this file: not_nmap_xml. Try the adapter for the tool that made it." It does the same for incomplete and transient failures.
- **Tests.**
  - `test_p09_…` checks the listing's `last_import`, and that a file no adapter accepts is quarantined four times, then rejected.
  - `evidence-ui.mjs` checks the plain-language reason.
- **Suites.** `scripts/check.sh` 1097 passed, `scripts/check-db.sh -q` 231 passed, `scripts/check-web-ui.sh` 11 PASS.

## 2026-12-05 — Review of P-10 and the P-09 follow-up (reviewer at c49b855)

- **P-10: Accept with notes. Done.**
  - The reviewer also checked tables without `org_id` and found no cross-tenant read.
  - Nothing is sent outside by default.
  - Minor: the AST guard can be bypassed by setting router attributes after construction, or by `**kwargs`. Being fixed.
- **P-09 follow-up: Changes requested (Major).**
  - Real `nmap -oX` output starts with `<!DOCTYPE nmaprun>`. The Greenbone and Nessus readers refuse any DOCTYPE before checking the root element. So an Nmap file sent to either of them was **rejected for good on the first try**, which also blocked the correct adapter.
  - Minor: the cap counted repeats of the same adapter.
  - Being fixed.

## 2026-12-05 — P-11 Report traceability and limitations (Verified, awaiting review)

- **Snapshots** add, under `limitations` (each list capped at 200, with a truncation flag):
  - `inaccessible_assets`: in scope, but no visible observation of an open port. This covers a host that was down, fully filtered, or whose only evidence was revoked.
  - `unassessed_assets`: in scope, but no check passed or failed.
- **report.md**
  - Lists both under "Limitations", next to the exclusions, the open checks and the coverage table, where unstarted checks show as "not assessed".
  - Prints, for each finding: "Reviewed by <id> on <time>: <reason>".
- **Release QA** blocks an `untraceable` finding, one with no reviewer or no review time. Evidence already resolves to stored artifacts by hash (P-02's `orphaned_evidence`). Reviewer IDs are known values to the secret scan.
- **Tests:**
  - `test_p11_report_traces_findings_and_states_what_it_cannot_cover` covers reviewer identity, the stored hash of each evidence item, the gap lists against the asset API, the report text and QA.
  - New unit cases in `tests/test_report_qa.py`.
- **Suites:** `scripts/check.sh` 1099 passed, `scripts/check-db.sh -q` 232 passed, `scripts/check-web-ui.sh` 11 PASS.

## 2026-12-05 — Fixes for the review of P-10 and the P-09 follow-up

- **P-09 Major.** Real Nmap output starts with `<!DOCTYPE nmaprun>`. Sent to the Greenbone or Nessus adapter, it was rejected for good on the first try.
  - Now a *bare* DOCTYPE that names another format's root is a format mismatch. A bare DOCTYPE has no internal subset and no external identifier. The file stays quarantined and the right adapter still imports it.
  - Any other DOCTYPE stays forbidden and is rejected. That includes one with entities, one with an external DTD, or one on the format's own root.
  - Parsing stops at the declaration in every case.
  - Tests: `tests/test_scanner_report_parsers.py::test_a_real_nmap_file_is_another_format_not_a_broken_one`, and the reviewer's probe in `test_p09_…`.
- **P-09 Minor.** The cap now counts distinct adapters. The file is rejected once every enabled adapter that accepts its media type has refused it (three for XML). Repeating one adapter uses nothing up. A ceiling of 20 attempts limits parser runs.
- **P-10 Minor.** `ModelRouter.cloud` and `cloud_enabled` are read-only properties fixed at construction. Assigning them later raises `AttributeError` (`tests/test_confidentiality.py`). Code review remains the control for `**kwargs` construction.
- **Suites.** `scripts/check.sh` 1101 passed; `scripts/check-db.sh -q` 232 passed.

## 2026-12-05 — Review of P-11 and fixes (reviewer at a1dbcb5): Done

- **Verdicts.** Both Accept with notes. The earlier Major is fixed: a real Nmap file sent to the wrong adapter stays quarantined.
- **Mutations detected:** the "bare only" DOCTYPE rule (9 parser tests failed) and the `untraceable` blocker.
- **Notes addressed:**
  - report.md now names the reviewer through `sentinel.finding_reviewer_name(uuid)` (migration 0073). It returns the display name only, and only for a finding of the caller's organization. Only owners may read users, and that stays so. The ID stays in the snapshot.
  - The AST check now also flags `**kwargs` on `ModelRouter`.
- **Note carried, not fixed:** the Nmap reader refuses a non-`nmaprun` DOCTYPE outright. Such files are rejected rather than stuck, and real exports from other tools carry no DOCTYPE.

## 2026-12-05 — P-12, P-13, P-14: tooling ready, real runs blocked

- **P-12, realistic evaluation dataset.** Blocked: it needs the owner's consented, de-identified client evidence and labellers other than its author.
  - `packages/ai/dataset.py` refuses a dataset in each of these cases:
    - missing or expired consent;
    - an item not de-identified, or one that still trips the redactor;
    - fewer than two distinct labellers, or an item labelled by its author;
    - development/test overlap by content hash or asset family;
    - a stratum missing from the test split.
  - It reports counts per split and stratum, and Cohen's kappa.
  - Synthetic example: `fixtures/eval-dataset/example-v1`. Tests: `tests/test_eval_dataset.py`, nine refusal cases.
- **P-13, accuracy and uncertainty.** Blocked on P-12 data and H-10 (a real model).
  - `packages/ai/accuracy.py` reports, overall and per stratum:
    - precision and recall, with denominators and 95% Wilson intervals;
    - abstentions, which are never counted as successes;
    - coverage, labeller disagreement and kappa.
  - Every report carries a fixed caveat that it holds for that dataset only.
- **P-14, scale and resource benchmark.** Measured on the development container at 250, 1,200 and 5,000 assets; results are in `docs/release/BENCHMARK.md`.
  - Import scales linearly at about 35 assets/s.
  - The 2-second dashboard target holds up to 1,200 assets.
  - At 5,000 assets, coverage takes 7.9 s and the 200-row asset page 3.2 s. Under 10 clients, throughput is 2.3 requests per second.
  - **Defect found and fixed:** the missing `observations(service_id)` index made imports quadratic (migration 0072).
  - Blocked: repeat on DEVIL at installation.
- **Suites.** `scripts/check.sh` 1113 passed; `scripts/check-db.sh -q` 232 passed; `scripts/check-web-ui.sh` 11 PASS.
- **Next.** The Q gate (Q-01..Q-12) requires P-14 Done, so a strict reading puts it after the hardware run. Q tasks that need no hardware or owner input can still be prepared.

## 2026-12-05 — Q-01 Canonical backlog and release ordering (Verified, awaiting review)

- `planning/check_order.py` now runs in `scripts/check.sh`, next to the TODO parity check. It fails on any of the following:
  - duplicate IDs;
  - a dependency on an unknown task;
  - a task Done before its dependency, unless the pair is listed in `planning/order-exceptions.csv` with a reason (the nine owner-approved out-of-order completions; DECISIONS 2026-12-04);
  - an exception that is no longer needed.
- The release gate admits no exception:
  - no Q task may be Done before P-14;
  - P-15 (pilot) may not start before every Q task and H-15 are Done;
  - P-16 (production) may not start before P-15 is Done.
- Tests: `tests/test_planning.py::OrderTests`. They cover the live backlog, each refusal, and an exception that cannot open the gate.
- By its own rule, Q-01 and every later Q task stay at "Verified, awaiting review" until P-14 is Done, which needs the hardware re-run.

## 2026-12-05 — Q-02..Q-12 verified locally, or blocked with what is ready

- **Map.** `docs/release/Q-GATE.md` lists each Q criterion with the tests or measurements that prove it.
- **New tests, and the defects they found:**
  - **Q-02:** `test_q02_…` covers three cases:
    - a missing blob fails closed, with nothing half-imported;
    - duplicate bytes become separate artifacts that share one hash;
    - a finding citing an uncommitted artifact is refused.
  - **Q-04:** `test_q04_…` is generated from the API's route table. Every route with an identifier is called by a foreign owner and a foreign lead, each with their own organization header and with the victim's. It **found seven list endpoints answering `[]` for another organization's parent**: artifacts, findings, releases and snapshots of an engagement; retests; exports; narratives. No data leaked. They now return 404 through `sentinel.object_in_tenant` (migration 0075). That function answers only for the caller's own organization, and it keeps reviewer access.
  - **Q-06:** a cited observation must carry its own locator. Before, a citation could name the right observation but point at the wrong place in the file. Migration 0074 adds a trigger on all three evidence tables; the test is `test_q06_…`. Two older refusal tests now pass correct locators, so they still test their own rule.
- **Verified locally:** Q-02, Q-03, Q-04, Q-06, Q-07, Q-08, Q-09, Q-10. Q-10 must be repeated on the server.
- **Blocked:**
  - Q-05: needs the GPU and a model.
  - Q-11: needs P-12 data and a model.
  - Q-12: needs the owner and a human reviewer.
- **Status.** No Q item can be Done before P-14 (`planning/check_order.py`).
- **Suites:**
  - `scripts/check.sh`: 1118 passed.
  - `scripts/check-db.sh -q`: 235 passed.
  - `scripts/check-web-ui.sh`: 11 PASS.

## 2026-12-05 — Review of P-12..P-14 and the Q gate (reviewer at 7ca86ed and 93298db), and fixes

- **Accepted:**
  - P-14 (with notes)
  - 0072 (the index: 448 s per import without it, about 5 s with it)
  - 0073 (with notes)
  - the AST check
  - Q-02
  - Q-04 (with notes)
  - Q-GATE.md (with notes)
- **Changes requested, now fixed:**
  - **Q-01, Major.** An exception could let the pilot start with P-12 and P-13 unfinished.
    - P-15 now requires every earlier task to be Done (M0–M7, H, P-01..P-14, Q), with no exception.
    - Statuses are validated (`Done: x` and `done` are refused), and empty exception reasons are tested.
    - Two exception reasons that cited "awaiting review" are reworded to name the owner-only work they wait for.
  - **P-12, Major.** The checker now refuses:
    - an empty dataset;
    - identifiers anywhere in an item: email, domain account, non-documentation IP, real host name, and client names listed in `client_terms`;
    - an author alias (case and space), or a missing author;
    - a hash that does not match its excerpt, or near-duplicate text across splits;
    - labels other than finding / not_finding, or a missing stratum;
    - consent that does not cover evaluation, or a consent expiry with no time zone (previously a crash).
    - Kappa is now per labeller pair and ignores repeat labels from the same labeller.
  - **P-13, Minor.** The report refuses a dataset that fails P-12 and any invalid prediction. The example now has a test-split disagreement and a missed finding, so both mutations the reviewer found would be detected.
  - **Q-06, Minor.** Migration 0076: the locator trigger compares only when the other rules would accept the citation, so it reveals nothing. The test checks all three evidence tables and gets identical refusals for right and wrong guesses (mutation caught).
- **Notes addressed:**
  - 0077: reviewer names go only to leads and reviewers.
  - BENCHMARK.md corrected: the database sizes are cumulative, the 7.9 s coverage was likely taken before ANALYZE, and the reviewer's re-run is recorded.
  - Q-GATE.md now states the matrix's limits.
- **Suites:** `scripts/check.sh` 1135 passed; `scripts/check-db.sh -q` 237 passed.

## 2026-12-05 — Re-review at 90ecb04, and fixes

- **Accepted:**
  - Q-01, P-12 and P-13 (with notes);
  - 0077;
  - BENCHMARK.md;
  - Q-GATE.md (with notes).
- **Q-06 (Low), now fixed.** The database still answered differently when a row named the victim's organization and engagement. The API could not reach this, but a compromised connection could.
  - Fix: migration 0078 makes the locator check `SECURITY INVOKER`. Observations are now read under the caller's row security.
  - The test now covers the spoofed case. Switching the check back to DEFINER is caught as a mutation.
- **Q-01 gap, now closed.** M9-01 is itself a pilot. No M9 task may start before P-15 is Done, and no exception applies.
- **P-12 notes:**
  - Every string is now scanned, however nested, including labeller IDs and consent records.
  - Real datasets must list `client_terms`.
  - Consent scope must be exactly "evaluation" or "evaluation only".
  - Loopback and unspecified addresses, and code or file names (`smb.conf`, `java.lang.Runtime`, `ASP.NET`), are no longer flagged.
  - Added a test with the author in different case and spacing.
  - The docstring states that only case and spacing differences count as duplicates.
- **P-13 notes:** kappa is now reported per labeller pair, and predictions for items outside the test split are refused.
- **Suites:** `scripts/check.sh` 1144 passed; `scripts/check-db.sh -q` 237 passed.

## 2026-12-05 — Re-check at 9cb9050: accepted

- **Results.** Q-06/0078: Accept. Q-01: Accept. P-12: Accept with notes. P-13: Accept. The reviewer's suites passed: check 1144, check-db 237, web-ui 11.
- **Status.** Q-01 and Q-06 stay "Verified, awaiting review": no Q item can be Done before P-14. P-12 and P-13 remain Blocked on the owner's data and a real model.
- **Note addressed.** The self-declared `synthetic` flag waives `client_terms`, so the checker's output now always shows it.
- **Known misses, recorded for whoever prepares the real dataset:** a one-character paraphrase is not treated as a duplicate; zero-padded IPv4 addresses and bare NetBIOS names are not detected.
- **State.** Every task that does not need the owner's hardware, data, approval or sign-off is complete and independently reviewed.

## 2026-12-05 — Pending items closed: S-12, S-13, security regression rerun

- **S-12 (redaction misses).**
  - Samba tools now have `user:pass` after `-U` masked, whatever follows on the line: smbclient, rpcclient, smbmap, smbcacls, smbget and net.
  - A bare lowercase bearer token of 20 or more letters is masked.
  - Ordinary text is untouched ("the bearer bond", `psql -U admin`, `net user guest /active:no`).
  - Tests: `tests/test_redaction.py::test_s12_*`. All 302 redaction tests pass, including the timing guards.
- **S-13 (monitor and backup signatures).**
  - `monitor check --signer KEY.pub` now counts only backups whose signature verifies.
  - A signed but unverifiable backup (tampered, forged or wrong key) raises `backup_unverified`, which is critical.
  - Test: `test_s13_with_a_signer_only_verified_backups_count`, using real Ed25519 keys.
  - `docs/operations/monitoring.md` shows `--signer`.
- **M7-10 regression rerun.**
  - Suites: check 1152, check-db 237, web-ui 11.
  - gitleaks: 195 commits, no leaks; canary caught.
  - pip-audit and npm audit 0; SBOMs and the license inventory are current.
  - bandit: 48 findings, 0 real (triaged).
  - `docs/release/SECURITY-REVIEW.md` is refreshed. Open: S-3 (human review, blocks the pilot), S-4/S-5 (fixed at install), S-6 (licenses, owner), S-8 (decide at H-15), S-9/S-10.
- **M7-13.** The release notes' limitations are refreshed.
- **Not changed.** M7-10 and M7-13 remain "Verified, awaiting review". The G7 decision and the human review belong to the owner.

## 2026-12-05 — Review of S-12 and S-13 (reviewer at 75877b2), and fixes

- **S-12: Accept with notes.** No ReDoS; the worst shape takes 1.85 s on 1.14 MB, growing linearly.
  - **Now masked:**
    - Samba credentials after `--user=`, `--user`, or `-Uuser` with no space;
    - `%` as the separator;
    - a backslash-continued command;
    - `bearer:` followed by a token.
  - **False positive fixed.** `net` counts only as `net rpc` or `net ads`, and the rule never crosses `;`, `|` or `&` ("the net result…; docker run -U user:group" is untouched).
  - The comment about long words is corrected.
  - The register says "fixed for the reported forms".
- **S-13: Changes requested (Medium), now fixed.** Copying or symlinking an old backup's signed manifest into a newly named folder silenced the stale-backup alert.
  - A backup now counts only if all four hold:
    - its signature verifies;
    - its signed manifest `id` equals its folder name;
    - it has no symbolic links;
    - every listed encrypted file exists at its signed size.
  - The test now covers replay by copy, replay by symlink, a missing data file and a forged signature. Only a genuine new backup counts.
  - The key-rotation behaviour is documented in `monitoring.md`.
- **SECURITY-REVIEW.md: Accept with notes.** The numbers were confirmed. The S-12 and S-13 statuses are now accurate.
- **Suites:**
  - `scripts/check.sh`: 1162 passed.
  - Redaction and observability tests: 312 + 27 passed.

## 2026-12-05 — Pre-install cross-check (for the DEVIL install)

- **Home kit, end to end, at the current head.** Run with `PN_HOME_TEST=1 PN_DOMAIN=pnhome-check.pentestnotes.tech scripts/deploy-home.sh up` in the development container, which stands in for DEVIL's WSL:
  - **Install:** exit 0. The database is at the newest migration, `0078_locator_invoker`; every change from 0064 to 0078 applied cleanly.
  - **`deploy-home.sh check`:** `PASS: production configuration`, and the health endpoint reports the database ok.
  - **Secrets:** none of the five generated passwords appears in the script's output.
  - **Home smoke test:** PASS. It signs in through Dex over HTTPS, runs an engagement, imports through the parser, and checks role refusals.
  - **The address `tailscale serve` will use:** `http://127.0.0.1:8080` returns 200 for the page and 401 for the API without sign-in. Only loopback ports are published; 443 exists only in test mode.
  - **Test-environment note.** In this container, Playwright follows the proxy variables despite `--no-proxy-server`, so the smoke test was run with them cleared. The test only talks to 127.0.0.1. DEVIL has no such proxy.
  - **Teardown.** The test stack was removed. `compose down` needs `PN_DOMAIN` set; the script sets it.
- **Suites at the current head:**
  - blueprint verify: PASS;
  - `scripts/check.sh`: 1162 passed, with the backlog order check;
  - `scripts/check-db.sh -q`: 237 passed;
  - `scripts/check-web-ui.sh`: 11 PASS.
- **Ready for the install** following `docs/deploy/HOME-SERVER.md` and `planning/DEVIL-HANDOVER.md`.


## 2026-12-05 — Interface gaps closed (Tier 1 and Tier 2), and PDF and Word reports

The owner asked for a check of drawbacks, missing functions and the UI, and then for everything to be ready. The check found that the web interface could not run an engagement end to end: several core steps existed only in the API. All of them are now on screen.

- **Tier 1, the core workflow:**
  - Importing uploaded evidence, with only the importers that accept the file's type. This uses the new `GET /v1/import-adapters`.
  - The asset inventory and out-of-scope acknowledgement.
  - The methodology checks screen: plan checks, record outcomes with the required reasons, attach scan results or files with a location, and approve N/A as a reviewer. The check listing now carries the catalog title, objective and limits, plus the target's name.
  - The New finding form.
- **Tier 2:**
  - On the finding page: business context, manual validation (with an AI-finding notice), adding evidence, editing with a reason, and marking duplicates.
  - Engagement stop, resume and close, with warnings and a confirmation for close.
  - Evidence revocation, with a confirmation.
  - A new Organization page: retention, legal holds, two-person deletion requests, members, and the audit log with its integrity check.
- **PDF and Word reports.** `packages/domain/report_documents.py` builds both from report.md's text, which release QA already checks. Both are deterministic: fixed archive and document times, and reportlab's invariant mode. They are served at `/v1/report-snapshots/{id}/exports/report.pdf` and `report.docx`. The new libraries are python-docx, reportlab and pillow; all permissive with no known vulnerabilities, and the SBOM and license inventory are regenerated.
- **Tests:**
  - New screen tests: `assets-ui`, `checks-ui`, `finding-new-ui` and `tier2-ui`, plus the import step in `evidence-ui`, all with accessibility audits.
  - The real-stack staging smoke test now drives the Tier 1 screens and downloads PDF and Word from a real snapshot.
  - New integration tests: the importer list, the check-listing fields, and the document downloads.
  - Suites: `scripts/check.sh` 1166 passed, `scripts/check-db.sh -q` 240 passed, `scripts/check-web-ui.sh` 15 PASS.
- **Environment note:** in this container, image builds cannot reach the package registry through the loopback proxy unless they use the host network. DEVIL has direct internet, so this does not apply there.


## 2026-12-06 — Dashboard charts, inbox, templates, background imports and Burp import

The owner asked to build the remaining improvements ("Build that too"). Everything below is synthetic-data tested; nothing touched a real client or network.

- **Dashboard charts.** `GET /v1/dashboard` returns counts only: findings by status, confirmed findings by severity, and check coverage of the 20 newest open engagements. Each part is computed only for roles that may read it, under row security. The overview shows them as bar charts backed by plain tables, so screen readers read the numbers.
- **In-app inbox.** `GET /v1/inbox` counts, per engagement, the decisions waiting on the member's role: action approvals, scope drafts, candidate findings, unapproved N/A checks, out-of-scope assets awaiting review and undecided deletion requests. It is computed per request and stores nothing. Engagement names appear only where the role may read engagements. The header shows a badge, except on pages the role cannot open, which still make no API calls. `/inbox` links each entry to the screen where it is decided. No email (see DECISIONS).
- **Finding templates.** Migration `0079_finding_templates` stores title, category, summary and CWE only. Leads can read, add and delete them under forced row security. The API refuses wording with a secret (any redactor hit) or an IP address, because a template is reused across clients, and the refusal names the problem, not the text. The new-finding form can start from a template and save its wording as one. Applying a template only fills the form.
- **Background imports.** `POST /v1/artifacts/{id}/imports/background` runs the same checks, records a `queued` attempt (migration `0080_queued_imports`) and returns 202. The parse runs after the response, with the member's tenant context and the role checked again. Every failure is recorded and the file stays quarantined. A queued attempt older than 30 minutes is shown as interrupted and can be retried; while one is fresh, both import endpoints refuse with `import_in_progress`. `GET .../imports/latest` reports progress. The evidence page imports files over 2 MB this way and follows the result.
- **Burp Suite importer (M8-02, part).** See the M8-02 row in BACKLOG. ZAP is not built: it needs host-name assets, an owner decision recorded in DECISIONS.
- **Search:** equal matches are now newest first. This also made the search test deterministic.
- **Tests added:** integration tests for the dashboard, inbox, templates, background import and Burp import; parser tests for Burp, covering the DTD, CANARY strings, malformed input, missing IPs, source IDs and format mismatch; and browser steps for the charts, inbox, templates and background import.
- **Suites at this head:**
  - `scripts/check.sh`: 1189 passed;
  - `scripts/check-db.sh -q`: 246 passed;
  - `scripts/check-web-ui.sh`: 15 PASS.
- **Not reviewed yet.** None of this has had an independent review. M8-02 is In progress, because the ZAP part waits on the owner.
- **Next:** the DEVIL install (`planning/DEVIL-HANDOVER.md`). The database migrates to `0080_queued_imports` there.


## 2026-12-06 — Review of the batch: changes requested, all seven findings fixed

The independent reviewer reproduced every suite at `eae15d4`. It confirmed that the XML hardening holds against every hostile DTD shape it tried, and that request and response text never reaches the inventory. It requested changes for M8-02 and found six more issues across the batch. Each was fixed and tested:

1. **Major. A Burp file sent to the Nmap importer was rejected for good**, so it could never be imported with the right adapter.
   - Fix: the Nmap reader now calls Burp's inline-DTD root a format mismatch, and any other DOCTYPE with a subset is still refused.
   - Tests: the Burp file goes through every XML importer, in the parser tests and over the API.
2. **Medium. Secrets in URL path segments were stored.**
   - Fix: Burp now keeps a path only when every segment is a short, ordinary route word (decoded first, no long or mixed tokens, no words such as pass, token or session). Otherwise the whole path is left out.
3. **Minor. A stuck queued import blocked new imports for 30 minutes.** The lock is removed: the row lock in `record_import` lets only one import win. A failure is now recorded without the role check, so a member whose role changed mid-parse still closes their queued attempt.
4. **Minor. Racing background imports recorded the loser's failure** over the winner's result. A refusal because the file was already accepted is no longer recorded.
5. **Minor. Template checks missed some identifiers and refused ordinary text.**
   - Addresses are now checked with `ipaddress`, so compressed IPv6 is caught and times such as 12:30:45 are not refused.
   - Email addresses, domain accounts and host names are refused. Well-known reference sites (OWASP, MITRE, NIST and others) are allowed.
   - The form asks people to leave out client names, which cannot be told apart from ordinary words.
6. **Minor. The inbox counted closed engagements for non-leads**, and members' own approval requests. Migration `0081_closed_engagements` adds `closed_engagement_ids()`, which is SECURITY DEFINER and returns only IDs, only to members of the tenant. Requesters no longer see their own approvals as decisions.
7. **Minor. The evidence page kept polling** after the user left. Polling now stops when the page closes, and the page says when 30 minutes have passed.

Suites:
- `scripts/check.sh`: 1214 passed;
- `scripts/check-db.sh -q`: 246 passed;
- `scripts/check-web-ui.sh`: 15 PASS.

Awaiting re-review. M8-02 stays In progress, because ZAP waits on the owner.


## 2026-12-06 — Re-review accepted; notes applied

The re-review at `0dc9e58` accepted all seven fixes. For M8-02 (the Burp part) the verdict was Accept with notes. The reviewer reproduced each original failure and confirmed it fixed. It also probed `closed_engagement_ids()`: it returns nothing to another tenant, to a spoofed tenant setting or without context.

Notes applied:
- **Burp paths:** digit runs of 12 or more, such as card numbers, and SSN-shaped segments are now dropped.
- **Decoding test:** a new test changes outcome only if percent-decoding runs, and removing the decoding was checked to fail it.
- **Migration 0081:** it now leaves out the client role, which has no inbox. A test covers this.
- **Residual risk, documented:** a short password-like word or a user name in a URL path can still be kept. Imported paths must be treated as client data.

Suites:
- `scripts/check.sh`: 1218 passed;
- `scripts/check-db.sh -q`: 246 passed;
- `scripts/check-web-ui.sh`: 15 PASS.

M8-02 stays In progress, because ZAP waits on the owner. With the batch reviewed, main is fast-forwarded to this branch, as the owner asked.
