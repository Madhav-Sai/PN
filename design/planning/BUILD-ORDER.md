# Build order — one milestone at a time

All tasks start unchecked. Estimates are planning ranges for a solo developer, not delivery promises. Complete tests and record evidence before proceeding. A realistic prototype may take 12–16 weeks part-time or longer depending on available hours and hardware; do not sacrifice isolation or evidence integrity for schedule.

| Milestone | Indicative order | Deliverable | Gate |
|---|---|---|---|
| M0 | Week 1 | Repo, decisions, fixtures, CI | G0 |
| M1 | Weeks 1–2 | Auth, tenant DB, scope and audit | G1 |
| M2 | Weeks 3–4 | Artifact import and inventory | G2 |
| M3 | Weeks 4–5 | Methodology, findings and evidence review | G3 |
| M4 | Weeks 6–7 | Local AI and curated knowledge | G4 |
| M5 | Weeks 8–9 | Durable agent orchestration | G5 |
| M6 | Weeks 10–11 | Dashboard, reports, retest, SysReptor | G6 |
| M7 | Weeks 12–13 | Deployment, resilience, security evaluation | G7 |
| M8 | After MVP | Web/API/AD/cloud/mobile/red-team review | G8 |
| M9 | After validated pilot | Enterprise hardening and commercial readiness | G9 |

## First development session
1. Copy blueprint into a new private repository as `design/`; do not overwrite existing PentestNotes/ScanRunner repositories.
2. Record hardware specs, chosen local model candidates and scope of MVP in DECISIONS.md. Review license and dependency choices.
3. Initialize repo with Python and TypeScript tooling, Compose dev skeleton, synthetic fixtures and CI. No target access or external AI.
4. Implement first thin slice: authenticated synthetic engagement -> fixture upload -> normalized asset -> evidence-linked candidate -> human review -> Markdown report. First use deterministic logic; AI added after core is verified.
5. Implement tasks in TODO order, using the previous task dependencies. Every task gets a small commit, tests and progress note. Never blindly generate all modules in one pass.

## Session workflow
Read current progress and git status; select next unblocked TODO ID; inspect existing code; write a small implementation plan; implement; run targeted tests then regression; update docs/contracts; record commit and exact test output in PROGRESS.md; mark done only if accepted. If uncertain, create decision record and do not bypass a gate. When handing work to another agent, include current commit, next ID, decisions and failing tests, not secrets or client data.

## MVP definition of done
G0–G7 pass; one authorized synthetic engagement works end-to-end without cloud AI; local model optional fallback to rule-only; no target execution; complete evidence integrity, tenant isolation, durable stop and recovery; reviewed report and retest; documented known limitations. Expansion milestones cannot weaken existing gates.

Version 2.0: complete the H hardening gate after M7 and before any pilot or production release; see docs/13-engineering-hardening.md, docs/14-evaluation-and-product-readiness.md and planning/REVIEW-AND-RELEASE.md.


**v3.0 readiness gate:** Read `docs/15-real-world-readiness.md`. Complete P-01 through P-16 after H-15 and before any client pilot or production release. The canonical backlog contains 187 tasks. Product scope remains evidence import and analyst-led assessment review, not target-facing autonomous execution.


**v4.0 controlling gate:** `planning/BACKLOG.csv` is canonical. Q-01–Q-12 must pass after P-14 and before P-15/P-16. See `docs/16-implementation-contracts.md`. This supersedes any conflicting earlier ordering. No pilot or production release before all applicable gates pass.
