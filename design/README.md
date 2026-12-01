# PN Sentinel — implementation blueprint

**Version:** 4.0 (planning baseline) | **Date:** 2026-12-01 | **Owner:** PentestNotes

PN Sentinel is a local-first, evidence-grounded agentic VAPT workspace for authorized engagements. It turns an approved target and rules of engagement into a tracked assessment, integrates analyst-collected evidence, adapts its review plan, correlates findings, and prepares professional reports. It is not an unrestricted autonomous offensive tool.

## Claude Code and Codex

Both assistants share `AGENTS.md`, `CLAUDE.md`, `planning/AGENT-COLLABORATION.md` and `planning/START-HERE.md`. Use one writer at a time and the other as reviewer. All instructions are included in this archive.

## Start here

1. Read `docs/01-product.md` and confirm the product boundaries.
2. Read `docs/02-architecture.md` and `docs/03-policy-threat-model.md` before writing application code.
3. Follow `planning/BUILD-ORDER.md` and check off `planning/TODO.md` in order. The CSV is a machine-readable copy of the backlog.
4. Give `planning/CODING-AGENT-PROMPT.md` to your coding assistant along with this repository. Work one milestone at a time.
5. Use `contracts/` to guide API and data contracts; these are draft specifications, not executable backend code.
6. Review `planning/ACCEPTANCE.md` at every milestone; record actual evidence of passing tests.

## File map

| File | Purpose |
|---|---|
| docs/01-product.md | Product requirements, roles, modes, scope, UI, MVP |
| docs/02-architecture.md | System components, trust boundaries, queues, failure handling |
| docs/03-policy-threat-model.md | Security policies, adversarial AI and data protection |
| docs/04-agent-engine.md | State machine, agent roles, structured reasoning, memory |
| docs/05-assessment-workflows.md | Network/web/API/AD/cloud/mobile/red-team review workflows |
| docs/06-data-evidence.md | Schema, evidence, tenancy, finding states and coverage |
| docs/07-ai-knowledge.md | Local AI, provider adapters, RAG, costs and privacy |
| docs/08-integrations-reporting.md | Import adapters, ScanRunner, SysReptor, report lifecycle |
| docs/09-ui-api.md | Dashboard, endpoints, permissions and event streaming |
| docs/10-deployment-operations.md | Dell/Mac deployment, backup, monitoring, security and cost |
| docs/11-quality-release.md | Evaluation, test strategy, release gate, commercialization |
| docs/12-references.md | Technical references and verification checklist |
| contracts/*.json | Draft schemas and synthetic sample engagement |
| planning/BUILD-ORDER.md | Sequential milestone instructions and dependencies |
| planning/TODO.md | Detailed checklist with IDs and acceptance criteria |
| planning/BACKLOG.csv | Importable backlog |
| planning/ACCEPTANCE.md | Go/no-go gates and test scenarios |
| planning/CODING-AGENT-PROMPT.md | Master instructions for implementation agents |
| planning/DECISIONS.md | Assumptions, unresolved decisions and risk register |
| planning/PROGRESS.md | Progress tracking template |

## Non-negotiables

- Authorization and signed rules of engagement are required; a target IP alone is insufficient.
- AI may propose review tasks, analyze data, and orchestrate approved bounded read-only workflows. Active/intrusive testing is performed independently by an authorized analyst; import its evidence. No autonomous exploitation, credential attacks, persistence, lateral movement, evasion, or arbitrary command execution.
- Every confirmed finding has immutable evidence and analyst approval; no fake screenshots or claims.
- Local/offline model mode is a first-class feature; cloud usage is opt-in with an enforced budget and data policy.
- No client data sent to external services or reused across tenants without explicit approval.
- Start with simulated/fixture-driven vertical slice before enabling any real integrations.

**Status:** design and backlog only. Nothing in this archive has been deployed, security-audited, or benchmarked. All thresholds and schedules are proposed targets, not guarantees.

Version 2.0: complete the H hardening gate after M7 and before any pilot or production release; see docs/13-engineering-hardening.md, docs/14-evaluation-and-product-readiness.md and planning/REVIEW-AND-RELEASE.md.


**v3.0 readiness gate:** Read `docs/15-real-world-readiness.md`. Complete P-01 through P-16 after H-15 and before any client pilot or production release. The canonical backlog contains 187 tasks. Product scope remains evidence import and analyst-led assessment review, not target-facing autonomous execution.


**v4.0 controlling gate:** `planning/BACKLOG.csv` is canonical. Q-01–Q-12 must pass after P-14 and before P-15/P-16. See `docs/16-implementation-contracts.md`. This supersedes any conflicting earlier ordering. No pilot or production release before all applicable gates pass.
